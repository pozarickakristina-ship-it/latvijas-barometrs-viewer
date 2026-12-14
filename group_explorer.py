"""Shared analysis view. The client only receives chart values, not the slice."""
import base64
import json
from hashlib import sha256
import zlib
from html import escape
from io import BytesIO

from trend_display import METHODS, _number, _period, trend_html, answer_color, months

MARK = b'<!--rh-cuts-v1:'
MIN_N = 30
COLORS = ('#156A80', '#7750AC')
COMMON = ('Dzimums', 'Vecuma grupa', 'Reģions', 'Tautība')


def period_key(p):
    return _period(p), p


def split_view(body):
    html, sep, payload = body.partition(MARK)
    return html, payload if sep else None


def thaw(payload):
    decoder = zlib.decompressobj()
    raw = decoder.decompress(base64.b64decode(payload[:-3], validate=True), 40_000_001)
    if not payload.endswith(b'-->') or len(raw) > 40_000_000 or not decoder.eof:
        raise ValueError('Nederīgi grupu dati.')
    return json.loads(raw)


def describe(filters):
    return ' · '.join(k + ': ' + ', '.join(v) for k, v in filters.items()) or 'Visi respondenti'


def combine(cells, dims, filters):
    """Combine disjoint cells first; apply the base rule after the union."""
    checks = [(dims.index(k), set(v)) for k, v in filters.items()]
    totals = {}
    for key, bucket in cells:
        if not all(key[i] in values for i, values in checks):
            continue
        for member, vec in bucket.items():
            if member not in totals:
                totals[member] = list(vec)
            else:
                totals[member] = [a + b for a, b in zip(totals[member], vec)]
    return totals


def point(totals, metric, q, answers, client):
    members = metric['members'] or [q]
    n = 0
    value = None
    if totals:
        if answers:
            vec = totals[q]
            n = vec[0]
            if vec[1]:
                value = 100 * sum(vec[5 + metric['answers'].index(a)] for a in set(answers)) / vec[1]
        elif metric['index']:
            n = min(totals[k][2] for k in members)
            if n and all(totals[k][3] for k in members):
                value = 100 * sum(totals[k][4] / totals[k][3] for k in members) / len(members)
    if client and n < MIN_N:
        return None, None
    return value, n


def results(data, indices, q, answers, filters, provide=None):
    metric = data['metrics'][q]
    client = provide is None
    dims = list(data['dimensions']) if client else list(dict.fromkeys(k for f in filters for k in f))
    rows = []
    for i in indices:
        wave = data['waves'][i]
        cells = wave['cells'] if client else provide(i, dims, q)
        for group, f in enumerate(filters):
            value, n = point(combine(cells, dims, f), metric, q, answers, client)
            rows.append(dict(period=wave['period'], source='AB'[group], answer='Vērtība',
                             value=value, n=n, weighted=wave['weighted']))
    return rows


def compute(data, indices, filters, provide):
    """Scan a survey once for the whole report, independent of the chart count."""
    dims = list(data['dimensions']) if provide is None else list(dict.fromkeys(k for f in filters for k in f))
    samples = []
    for i in indices:
        wave = data['waves'][i]
        cells = wave['cells'] if provide is None else provide(i, dims)
        for group, f in zip('AB', filters):
            samples.append((dict(period=wave['period'], source=group, weighted=wave['weighted']),
                            combine(cells, dims, f)))
    return samples


def chart_item(samples, metric, q, percent, chosen, client, manual):
    distribution = percent and not chosen
    series = metric['answers'] if distribution else ['Vērtība']
    rows = []
    for info, totals in samples:
        for answer in series:
            value, n = point(totals, metric, q, [answer] if distribution else chosen, client)
            rows.append(dict(info, answer=answer, value=value, n=n))
    title = caption(q, metric)
    if percent:
        title += ' · ' + ('Atbilžu sadalījums' if distribution else ' + '.join(chosen)) + ' (%)'
    elif not metric['members']:
        title += ' · Indekss'
    return dict(rows=rows, title=title, unit='%' if percent else 'Indekss', composite=bool(metric['members']),
                distribution=distribution, manual=manual, q=q, percent=percent)


def workbook(rows, labels, title, method, unit, composite):
    return export_book([dict(rows=rows, title=title, unit=unit, composite=composite,
                             distribution=False, manual=True)], labels, method)


def export_book(items, labels, method):
    """Display and Excel use the same masked rows; no project lookup at download."""
    import xlsxwriter
    buf = BytesIO()
    book = xlsxwriter.Workbook(buf, {'in_memory': True, 'strings_to_formulas': False,
                                    'strings_to_urls': False})
    book.formats[0].set_font_name('Arial')
    head = book.add_format(dict(font_name='Arial', bold=True, font_color='white', bg_color='#203047'))
    num = book.add_format(dict(font_name='Arial', num_format='0.00'))
    desc = book.add_format(dict(font_name='Arial', font_color='#233A50', text_wrap=True, valign='vcenter'))
    sheets = [book.add_worksheet('Grafiks' if len(items)==1 else f'Grafiks {i+1:02d}') for i in range(len(items))]
    data = book.add_worksheet('dati')
    data.set_column(0, 0, 27)
    data.set_column(1, 24, 23)
    data.freeze_panes(1, 1)
    cursor = 0
    for front, item in zip(sheets, items):
        title, rows = item['title'], item['rows']
        front.hide_gridlines(2)
        front.set_column('A:A', 120)
        for i, line in enumerate([title, method] + labels):
            front.write_string(i, 0, line, desc)
            front.set_row(i, 32 if len(line) < 160 else 70)
        periods = list(dict.fromkeys(r['period'] for r in rows)) if item['manual'] else months(rows)
        answers = list(dict.fromkeys(r['answer'] for r in rows))
        lookup = {(r['period'], r['source'], r['answer']): r for r in rows}
        stacked = item['distribution']
        line = len(periods)>1 and not stacked
        data.write_row(cursor, 0, ['Periods','Svērti dati'], head)
        first = cursor+1
        last = cursor+len(periods)
        for i, p in enumerate(periods, first):
            data.write_string(i, 0, p)
            r = lookup.get((p, 'A', answers[0]))
            if r:
                data.write_string(i, 1, 'Jā' if r['weighted'] else 'Nē')
        series = []
        for j, label in enumerate(labels):
            group = 'AB'[j]
            start = 2+j*(1+len(answers))
            for a, answer in enumerate(answers):
                name = answer if stacked else item['unit']
                col = start+a
                data.write_string(cursor, col, group+' · '+name, head)
                for i, p in enumerate(periods, first):
                    r = lookup.get((p, group, answer))
                    if r and r['value'] is not None:
                        data.write_number(i, col, r['value'], num)
                    if a==0 and r and r['n'] is not None:
                        data.write_number(i, start+len(answers), r['n'])
                color = answer_color(answer) if stacked else COLORS[j]
                series.append((group, answer if stacked else group, col, color))
            data.write_string(cursor, start+len(answers), group + (' · min. n' if item['composite'] else ' · n'), head)
        data.write_string(last+1, 0, title+' · '+method)
        for j, label in enumerate(labels):
            data.write_string(last+2+j, 0, label)
        cursor = last+3+len(labels)
        chart_row = len(labels)+3
        for group in ('AB'[:len(labels)] if stacked else ['']):
            chart = book.add_chart({'type':'line' if line else 'column', **({'subtype':'stacked'} if stacked else {})})
            chart.set_size({'width': max(810, min(2200, len(periods)*48)), 'height': 415})
            chart.set_title({'name': ((group+' · ' if group else '')+title)[:210], 'name_font': {'name':'Arial', 'size':13}})
            chart.set_y_axis({'name': item['unit'], 'num_format':'0', **({'min':0, 'max':100} if stacked else {})})
            chart.set_legend({'position':'bottom', 'font':{'name':'Arial'}})
            chart.show_blanks_as('gap')
            for g, name, col, color in (reversed(series) if stacked else series):
                if group and g != group:
                    continue
                style = {'line':{'color': color, 'width':2}, 'marker':{'type':'circle', 'size':5,
                         'fill':{'color':color}, 'border':{'color':color}}} if line else {'fill':{'color':color}}
                pos = ('above' if g=='A' else 'below') if line else 'center' if stacked else 'outside_end'
                chart.add_series(dict(name=name, categories=['dati',first,0,last,0], values=['dati',first,col,last,col],
                                      data_labels={'value':True,'num_format':'0;-0;;' if stacked else '0',
                                                   'position':pos,'font':{'name':'Arial'}}, **style))
            front.insert_chart(chart_row, 0, chart)
            chart_row += 22
        front.write_string(chart_row, 0, 'Datu avots: SKDS veiktas aptaujas', desc)
    book.close()
    return buf.getvalue()


def pick_groups(st, options, key):
    names = [k for k in COMMON if k in options] + [k for k in options if k not in COMMON]
    names = [k for k in names if options[k]]
    root = key + 'cut_'
    def reset():
        for k in list(st.session_state):
            if k.startswith(root):
                del st.session_state[k]

    def fields(keys, prefix):
        out = {}
        for start in range(0, len(keys), 4):
            chunk = keys[start:start+4]
            for col, k in zip(st.columns(len(chunk)), chunk):
                chosen = col.multiselect(k, options[k], key=prefix+k, placeholder='Visi')
                if chosen:
                    out[k] = chosen
        return out

    def compare_values(field, values):
        st.session_state[root+'mode'] = 'Salīdzināt grupas'
        st.session_state[root+'axis'] = field
        for code, value in zip('AB', values):
            st.session_state[root+code+'axis_'+field] = [value]

    start, clear = st.columns([5, 1])
    compare = start.radio('Grupas', ['Viena grupa', 'Salīdzināt grupas'], horizontal=True,
                          label_visibility='collapsed', key=root+'mode') == 'Salīdzināt grupas'
    clear.button('Notīrīt', key=key+'clear', on_click=reset, help='Notīrīt grupu filtrus')
    axis = None
    separate = False
    if compare:
        independent = 'Atsevišķi nosacījumi katrai grupai'
        chooser, left, right = st.columns(3)
        axis = chooser.selectbox('Salīdzināt pēc', names[:1] + [independent] + names[1:], key=root+'axis')
        separate = axis == independent
    available = [k for k in names if k != axis]
    if separate:
        st.caption('Katrai grupai izvēlieties savus nosacījumus. Tukša grupa ietver visus respondentus.')
        extra = st.multiselect('Papildu pazīmes', available[4:], key=root+'extras') if len(available)>4 else []
        keys = available[:4] + extra
        result = []
        for col, code in zip(st.columns(2), 'AB'):
            with col:
                st.markdown('**Grupa ' + code + '**')
                current = {}
                for i in range(0, len(keys), 2):
                    current.update(fields(keys[i:i+2], root+code+'_'))
                result.append(current)
        return result

    if compare:
        values = options[axis]
        def group(col, code, default):
            widget = root+code+'axis_'+axis
            return col.multiselect('Grupa ' + code + ' · ' + axis, values,
                                   default=None if widget in st.session_state else default,
                                   key=widget, placeholder='Visi respondenti')
        a = group(left, 'A', values[:1])
        b = group(right, 'B', values[1:2])
        def use_all(code):
            st.session_state[root+code+'axis_'+axis] = []
        for col, code in [(left, 'A'), (right, 'B')]:
            col.button('Visi · bez šī ierobežojuma', key=root+code+'all', type='tertiary',
                       on_click=use_all, args=(code,))
        if available:
            st.markdown('**Kopīgie filtri abām grupām**')
    quick = [k for k in available if k in COMMON]
    if not quick:
        quick = available[:4]
    common = fields(quick, root+'common_')
    other = [k for k in available if k not in quick]
    if other:
        with st.expander('Citas pazīmes · ' + str(len(other))):
            more = st.multiselect('Pievienot filtrus', other, key=root+'more_'+str(axis),
                                  placeholder='Piemēram, izglītība vai ienākumi')
            common.update(fields(more, root+'common_'))
    st.caption('Tukšs lauks — visi. Vairākas vērtības vienā laukā veido vienu grupu. Filtri attiecas uz visiem grafikiem.')
    if not compare:
        for k, values in common.items():
            if len(values)==2:
                st.button('Salīdzināt atsevišķi: ' + ' un '.join(values), key=root+'compare_'+k,
                          on_click=compare_values, args=(k, values))
        return [common]
    return [dict({axis: v} if v else {}, **common) for v in (a, b)]



def caption(q, metric):
    prefix = q.rsplit('_', 1)[-1].upper() + ' · ' if q.startswith('barometer_n') else ''
    return prefix + metric['name']


def choose_scope(st, data, key):
    sources = list(dict.fromkeys(w['source'] for w in reversed(data['waves'])))
    a, b, c = st.columns([1, 1, 1.5])
    source = a.selectbox('Aptauja', sources, format_func=lambda s: METHODS.get(s, s), key=key+'source')
    indices = [i for i, w in enumerate(data['waves']) if w['source'] == source]
    dates = [data['waves'][i]['period'] for i in indices]
    manual = False
    if len(dates)>1:
        modes = ['Pēdējās 12 aptaujas', 'Pēdējās 24 aptaujas', 'Visas aptaujas', 'Izvēlēties periodus']
        mode = b.selectbox('Periods', modes, key=key+'window', index=2 if data.get('start') else 0)
        if mode == modes[-1]:
            manual = True
            chosen = st.multiselect('Aptaujas', dates[::-1], default=[dates[-1]], key=key+'dates_'+source)
            indices = [i for i, p in zip(indices, dates) if p in chosen]
        elif mode != modes[2]:
            indices = indices[-(12 if mode == modes[0] else 24):]
    else:
        b.caption('Periods · ' + dates[0])
    metrics = data['metrics']
    ids = list(metrics)
    form = c.selectbox('Grafiki', ['Visi grafiki', 'Tikai atbildes · %', 'Tikai indeksi', 'Izvēlēties grafikus']
                       if any(m['answers'] for m in metrics.values()) and any(m['index'] for m in metrics.values())
                       else ['Visi grafiki','Izvēlēties grafikus'], key=key+'form')
    choices = [(q, p) for q in ids for p in (True,False)
               if (metrics[q]['answers'] and form!='Tikai indeksi' if p else metrics[q]['index'] and form!='Tikai atbildes · %')]
    if form == 'Izvēlēties grafikus':
        choices = st.multiselect('Rādīt tikai šos grafikus', choices, key=key+'charts',
                                 format_func=lambda x:caption(x[0], metrics[x[0]])+(' · %' if x[1] else ' · Indekss'),
                                 placeholder='Meklējiet pēc numura vai nosaukuma')
    return source, indices, choices, manual or data.get("start", {}).get("manual", False)


def show_cards(st, rows, labels, unit, composite):
    latest = rows[-len(labels):]
    n_label = 'min. n' if composite else 'n'
    blocks = []
    for j, (row, label) in enumerate(zip(latest, labels)):
        n = row['n']
        amount = '—' if row['value'] is None else str(_number(row['value'])) + (' %' if unit=='%' else '')
        base = f'{n_label} = {n}' if n is not None else 'Nav datu vai n < 30'
        if n is not None and 0 < n < MIN_N:
            base += ' · maza grupa'
        blocks.append((COLORS[j], label, amount, base))
    if len(labels)==2:
        a, b = [v['value'] for v in latest]
        diff = '—' if a is None or b is None else f'{_number(a-b):+d}' if _number(a-b) else '0'
        blocks.append(('#51647C', 'Starpība · A − B', diff, 'Procentpunkti' if unit=='%' else 'Indeksa punkti'))
    panes = ''.join(f'<div style="flex:1 1 120px;min-width:0;background:#F3F6FA;border-top:3px solid {ink};'
                    f'border-radius:8px;box-sizing:border-box;padding:10px 12px;overflow-wrap:anywhere">'
                    f'<b style="color:{ink};font-size:26px">{amount}</b> &nbsp; {base}'
                    f'<div style="margin-top:5px">{escape(label)}</div></div>'
                    for ink, label, amount, base in blocks)
    st.html('<div style="display:flex;flex-wrap:wrap;gap:12px;color:#21364C;font:14px/1.45 Arial">'+panes+'</div>')



def download_button(st, items, labels, method, key, authorize, single=False):
    available = [item for item in items if any(r['value'] is not None for r in item['rows'])]
    def download():
        if authorize:
            authorize()
        return export_book(available, labels, method)
    text = 'Šis grafiks · Excel' if single else f'Lejupielādēt visus redzamos grafikus · Excel ({len(available)})'
    st.download_button(text, download, 'barometrs-grupas.xlsx',
                       'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                       key=key, on_click='ignore', disabled=not available, type='tertiary' if single else 'primary')


def draw_item(st, item, labels, method, key, authorize):
    rows = item['rows']
    dist = item['distribution']
    latest = rows[-1]['period']
    has_data = any(r['value'] is not None for r in rows)
    if not has_data:
        st.info('Šai atlasei nav pieejamu rezultātu. Paplašiniet periodu vai noņemiet kādu filtru.')
        return
    if not dist:
        show_cards(st, rows, labels, item['unit'], item['composite'])
    else:
        latest_bases = {r['source']:r['n'] for r in rows if r['period']==latest}
        for j, (g,n) in enumerate(latest_bases.items()):
            base = 'n = '+str(n) if n is not None else 'Nav datu vai n < 30'
            st.html(f'<div style="font:14px Arial;color:{COLORS[j]}">{escape(labels[j])} · <b>{base}</b></div>')
    if rows[0]['period']!=latest or dist:
        st.html(trend_html(rows, index=not dist, colors={} if dist else dict(zip('AB', COLORS)),
                           height=155 if dist and len(labels)>1 else 215, observed_only=item['manual'],
                           series_names=None if dist else labels))
    else:
        bars = []
        for j, r in enumerate(rows):
            if r['value'] is None:
                continue
            scale = 1 if item['percent'] else .5
            pivot = 0 if item['percent'] else 50
            width = min(100 * scale, abs(r['value']) * scale)
            offset = pivot - width if r['value'] < 0 else pivot
            bars.append(f'<div style="display:flex;align-items:center;gap:14px;margin:12px 0">'
                        f'<b>{r["source"]}</b><div style="background:#EEF2F7;flex:1;position:relative;height:22px">'
                        f'<div style="position:absolute;left:{offset}%;width:{width}%;height:100%;background:{COLORS[j]}"></div>'
                        f'<div style="position:absolute;left:{pivot}%;height:100%;border-left:1px solid #718196"></div>'
                        f'</div><b style="min-width:36px">{_number(r["value"])}</b></div>')
        st.html(''.join(bars))
        st.caption('Datu avots: SKDS veiktas aptaujas')
    with st.expander('Skaitļi un respondentu skaits'):
        table = []
        for r in rows:
            table.append({'Periods': r['period'], 'Grupa': r['source'],
                          **({'Atbilde': r['answer']} if dist else {}),
                          item['unit']: str(_number(r['value'])) if r['value'] is not None else '—',
                          'Min. n' if item['composite'] else 'n': str(r['n']) if r['n'] is not None else '—',
                          'Svērti dati': 'Jā' if r['weighted'] else 'Nē'})
        st.dataframe(table, hide_index=True, width='stretch')
    download_button(st, [item], labels, method, key, authorize, single=True)


def apply_start(st, key, options, start):
    """Seed visible controls only once. Never infer additional permissions."""
    if not start or st.session_state.get(key+'started'):
        return
    root = key+'cut_'
    filters = start['filters']
    names = [k for k in COMMON if k in options]+[k for k in options if k not in COMMON]
    if len(filters)==2:
        st.session_state[root+'mode'] = 'Salīdzināt grupas'
        axis = start.get('axis')
        if axis not in names:
            st.session_state[root+'axis'] = 'Atsevišķi nosacījumi katrai grupai'
            st.session_state[root+'extras'] = [k for k in names[4:] if any(k in f for f in filters)]
            for code, f in zip('AB', filters):
                for k, values in f.items():
                    st.session_state[root+code+'_'+k] = values
        else:
            st.session_state[root+'axis'] = axis
            for code, f in zip('AB', filters):
                st.session_state[root+code+'axis_'+axis] = f.get(axis, [])
    else:
        axis = None
    if len(filters)==1 or axis in names:
        available = [k for k in names if k != axis]
        quick = [k for k in available if k in COMMON] or available[:4]
        st.session_state[root+'more_'+str(axis)] = [k for k in filters[0] if k in available and k not in quick]
        for k, values in filters[0].items():
            if k != axis:
                st.session_state[root+'common_'+k] = values
    for q, answers in start.get('answers', {}).items():
        st.session_state[key+'ans_'+q] = answers
    st.session_state[key+'started'] = True


def explorer(data, key, provide=None, authorize=None, handoff=None):
    import streamlit as st
    client = provide is None
    apply_start(st, key, data['dimensions'], data.get('start'))
    tag = 'ga'+sha256(key.encode()).hexdigest()[:10]
    st.html(f'''<style>
    .st-key-nav_{tag} {{position:sticky;top:3.75rem;background:white;z-index:5;}}
    .st-key-filter_{tag} [data-baseweb="tag"] {{background:#126879;}}
    .st-key-filter_{tag} [data-testid="stVerticalBlock"] {{gap:0.6rem;}}
    </style>''')
    with st.container(border=True,key='filter_'+tag):
        st.html(f'<div id="{tag}-filters" style="scroll-margin-top:120px;display:flex;justify-content:space-between;font:600 16px Arial;color:#233A50">'
                'Atlase visiem grafikiem'
                f'<a href="#{tag}-results" target="_self" style="color:#126879;text-decoration:none">Skatīt grafikus ↓</a></div>')
        source, indices, choices, manual = choose_scope(st, data, key)
        filters = pick_groups(st, data['dimensions'], key)
    if not indices or not choices:
        st.info('Izvēlieties vismaz vienu aptauju un grafiku.')
        return
    if len(filters)==2 and all(set(filters[0].get(k, [])) == set(filters[1].get(k, []))
                               for k in set(filters[0]) | set(filters[1])):
        st.info('Abas grupas ir vienādas. Mainiet A vai B grupas nosacījumus.')
        return
    method = METHODS.get(source, source)
    periods = [data['waves'][i]['period'] for i in indices]
    labels = [letter+' · '+describe(f) for letter, f in zip('AB', filters)]
    dates = periods[0] if len(periods)==1 else periods[0]+' – '+periods[-1]
    metrics = data['metrics']
    ids = list(dict.fromkeys(q for q, _ in choices))
    def jump(anchor, text):
        return f'<a href="#{tag}-{anchor}" target="_self" style="color:#135774;font-weight:600;text-decoration:none;padding:6px 9px;white-space:nowrap">{escape(text)}</a>'
    anchors = ''.join(jump(i, q.split('_')[-1].upper() if q.startswith('barometer_n') else
                           {'barometer_overall':'Kopējais','barometer_present':'Tagadne','barometer_future':'Nākotne'}.get(q,metrics[q]['name']))
                      for i,q in enumerate(ids))
    with st.container(key='nav_'+tag):
        st.html(f'<nav style="display:flex;align-items:center;overflow-x:auto;background:#EFF5F9;border-radius:10px;font:14px Arial;padding:4px">'
                +jump('filters','↑ Filtri')+jump('results','Excel')+anchors+'</nav>')
    st.html(f'<div id="{tag}-results" style="scroll-margin-top:125px;font:600 17px Arial;color:#233A50">Rezultāti · {escape(method)} · {escape(dates)}</div>')
    for j, label in enumerate(labels):
        st.html(f'<div style="font:600 15px Arial;color:{COLORS[j]};border-left:4px solid {COLORS[j]};padding-left:10px">{escape(label)}</div>')
    samples = compute(data, indices, filters, provide)
    actions = st.container()
    notice = st.empty()
    items, answers = [], {}
    for i, q in enumerate(ids):
        m = metrics[q]
        kinds = [p for p in (True, False) if (q, p) in choices]
        with st.container(border=True):
            st.html(f'<div id="{tag}-{i}" style="scroll-margin-top:125px;font:600 21px Arial;color:#203047">{escape(caption(q, m))}</div>')
            if m['question']:
                st.caption(m['question'])
            if True in kinds:
                answers[q] = st.multiselect('Atbildes · %', m['answers'], key=key+'ans_'+q,
                                             placeholder='Visas atbildes · izvēlieties vienu vai vairākas, lai salīdzinātu īpatsvaru',
                                             help='Tukšs lauks rāda pilnu sadalījumu. Atlasītās atbildes summē vienā rādītājā abām grupām.')
            panes = st.columns(len(kinds))
            for col, percent in zip(panes, kinds):
                chosen = answers[q] if percent else []
                item = chart_item(samples, m, q, percent, chosen, client, manual)
                items.append(item)
                with col:
                    heading = (' + '.join(chosen) or 'Atbilžu sadalījums')+' · %' if percent else 'Indekss'
                    st.markdown('**'+heading+'** · '+periods[-1])
                    draw_item(st, item, labels, method, key+'xlsx_'+q+str(percent), authorize)
    if not any(r['value'] is not None for t in items for r in t['rows']):
        notice.info('Šai atlasei nav pieejamu rezultātu. Paplašiniet periodu vai noņemiet kādu filtru.')
    elif not client and any(0 < r['n'] < MIN_N for t in items for r in t['rows']):
        notice.warning('Dažos periodos n < 30. Mazas grupas rezultāti nav pietiekami droši secinājumiem.')
    with actions:
        st.caption('n — nesvērtais atbilžu skaits. Kopējiem indeksiem rāda mazāko jautājumu bāzi.' +
                   (' Rezultātus ar n < 30 nerāda.' if client else ''))
        download_button(st, items, labels, method, key+'all_excel', authorize)
        if handoff and any(r['value'] is not None for t in items for r in t['rows']):
            handoff(dict(source=source, periods=periods, choices=choices, filters=filters,
                         axis=st.session_state.get(key+'cut_axis') if len(filters)>1 else None,
                         answers=answers, manual=manual))


def switch(st, key, active=False):
    return st.radio('Skats', ['Pārskats', 'Grupu analīze'], horizontal=True, index=int(active),
                    key=key+'view', help='Grupu analīzē vienreiz izvēlieties filtrus visam pārskatam.') == 'Grupu analīze'


def client_view(body, key, authorize=None):
    import streamlit as st
    html, payload = split_view(body)
    if payload:
        data = thaw(payload)
        if switch(st, key, active=bool(data.get('start'))):
            explorer(data, key, authorize=authorize)
            return None
        st.session_state.pop(key+'started',None)
    return html
