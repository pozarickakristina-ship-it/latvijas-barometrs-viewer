"""Shared analysis view. The client only receives chart values, not the slice."""
import base64
import json
import zlib
from html import escape
from io import BytesIO

from trend_display import METHODS, _number, _period, trend_html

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


def point(cells, dims, filters, metric, q, answers, client):
    """Combine disjoint cells first; apply the base rule after the union."""
    checks = [(dims.index(k), set(v)) for k, v in filters.items()]
    members = metric['members'] or [q]
    totals = {}
    for key, bucket in cells:
        if not all(key[i] in values for i, values in checks):
            continue
        for member in members:
            vec = bucket[member]
            if member not in totals:
                totals[member] = list(vec)
            else:
                totals[member] = [a + b for a, b in zip(totals[member], vec)]
    n = 0
    value = None
    if totals:
        if answers:
            vec = totals[q]
            n = vec[0]
            if vec[1]:
                value = 100 * sum(vec[5 + metric['answers'].index(a)] for a in set(answers)) / vec[1]
        elif metric['index']:
            n = min(v[2] for v in totals.values())
            if n and all(v[3] for v in totals.values()):
                value = 100 * sum(v[4] / v[3] for v in totals.values()) / len(members)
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
            value, n = point(cells, dims, f, metric, q, answers, client)
            rows.append(dict(period=wave['period'], source='AB'[group], answer='Vērtība',
                             value=value, n=n, weighted=wave['weighted']))
    return rows


def workbook(rows, labels, title, method, unit, composite):
    import xlsxwriter
    buf = BytesIO()
    book = xlsxwriter.Workbook(buf, {'in_memory': True, 'strings_to_formulas': False,
                                    'strings_to_urls': False})
    front = book.add_worksheet('Grafiks')
    data = book.add_worksheet('dati')
    head = book.add_format(dict(font_name='Arial', bold=True, font_color='white', bg_color='#203047'))
    num = book.add_format(dict(font_name='Arial', num_format='0.00'))
    front.hide_gridlines(2)
    front.set_column('A:A', 115)
    desc = book.add_format(dict(font_name='Arial', font_color='#233A50', text_wrap=True, valign='vcenter'))
    for i, line in enumerate([title, method] + labels):
        front.write_string(i, 0, line, desc)
        front.set_row(i, 32 if len(line) < 160 else 70)
    periods = list(dict.fromkeys(r['period'] for r in rows))
    lookup = {(r['period'], r['source']): r for r in rows}
    line = len(periods) > 1
    chart = book.add_chart({'type': 'line' if line else 'column'})
    chart.set_size({'width': 790, 'height': 388})
    chart.set_title({'name': title[:180], 'name_font': {'name': 'Arial', 'size': 13}})
    chart.set_y_axis({'name': unit, 'num_format': '0'})
    chart.set_legend({'position': 'bottom'})
    data.set_column(0, 6, 21)
    data.write_string(0, 0, 'Periods', head)
    data.write_string(0, 1, 'Svērti dati', head)
    for i, p in enumerate(periods, 1):
        data.write_string(i, 0, p)
        data.write_string(i, 1, 'Jā' if lookup[p, 'A']['weighted'] else 'Nē')
    for j, label in enumerate(labels):
        group = 'AB'[j]
        col = 2 + 2*j
        data.write_string(0, col, group + ' · ' + unit, head)
        data.write_string(0, col+1, group + (' · min. n' if composite else ' · n'), head)
        for i, p in enumerate(periods, 1):
            row = lookup[p, group]
            if row['value'] is not None:
                data.write_number(i, col, row['value'], num)
            if row['n'] is not None:
                data.write_number(i, col+1, row['n'])
        style = {'line': {'color': COLORS[j], 'width': 2},
                 'marker': {'type': 'circle', 'size': 5, 'fill': {'color': COLORS[j]},
                            'border': {'color': COLORS[j]}}} if line else {'fill': {'color': COLORS[j]}}
        chart.add_series(dict(name=group, categories=['dati', 1, 0, len(periods), 0],
                              values=['dati', 1, col, len(periods), col],
                              data_labels={'value': True, 'num_format': '0',
                                           'position': ('above' if j == 0 else 'below') if line else 'outside_end'},
                              **style))
        data.write_string(len(periods)+2+j, 0, label)
    data.freeze_panes(1, 1)
    front.insert_chart(len(labels)+3, 0, chart)
    front.write_string(len(labels)+24, 0, 'Datu avots: SKDS veiktas aptaujas', desc)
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
        for start in range(0, len(keys), 2):
            chunk = keys[start:start+2]
            for col, k in zip(st.columns(len(chunk)), chunk):
                chosen = col.multiselect(k, options[k], key=prefix+k, placeholder='Visi')
                if chosen:
                    out[k] = chosen
        return out

    start, clear = st.columns([3, 1])
    compare = start.radio('Grupas', ['Viena grupa', 'Salīdzināt grupas'], horizontal=True,
                          label_visibility='collapsed', key=root+'mode') == 'Salīdzināt grupas'
    clear.button('Notīrīt', key=key+'clear', on_click=reset, help='Notīrīt grupu filtrus')
    axis = None
    separate = False
    if compare:
        independent = 'Atsevišķi nosacījumi katrai grupai'
        axis = st.selectbox('Salīdzināt pēc', names[:1] + [independent] + names[1:], key=root+'axis')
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
                for k in keys:
                    current.update(fields([k], root+code+'_'))
                result.append(current)
        return result

    if compare:
        values = options[axis]
        left, right = st.columns(2)
        def group(col, code, default):
            return col.multiselect('Grupa ' + code + ' · ' + axis, values, default=default,
                                   key=root+code+'axis_'+axis, placeholder='Visi respondenti')
        a = group(left, 'A', values[:1])
        b = group(right, 'B', values[1:2])
        if available:
            st.markdown('**Kopīgie filtri**')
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
    st.caption('Tukšs lauks — visi. Vienā laukā izvēles summējas, starp laukiem jāizpildās visiem nosacījumiem.')
    if not compare:
        return [common]
    return [dict({axis: v} if v else {}, **common) for v in (a, b)]


def pick_metric(st, data, key):
    metrics = data['metrics']
    def caption(q):
        prefix = q.rsplit('_', 1)[-1].upper() + ' · ' if q.startswith('barometer_n') else ''
        return prefix + metrics[q]['name']
    sources = list(dict.fromkeys(w['source'] for w in reversed(data['waves'])))
    cols = st.columns([2, 1, 1] if len(sources) > 1 else [2, 1])
    q = cols[0].selectbox('Jautājums vai kopējais indekss', list(metrics), format_func=caption,
                          key=key+'metric')
    source = sources[0]
    if len(sources)>1:
        source = cols[1].selectbox('Aptauja', sources, format_func=lambda s: METHODS.get(s, s), key=key+'source')
    indices = [i for i, w in enumerate(data['waves']) if w['source'] == source]
    dates = [data['waves'][i]['period'] for i in indices]
    manual = False
    if len(dates)>1:
        modes = ['Pēdējās 12 aptaujas', 'Pēdējās 24 aptaujas', 'Visas aptaujas', 'Izvēlēties periodus']
        mode = cols[-1].selectbox('Periods', modes, key=key+'window')
        if mode == modes[-1]:
            manual = True
            chosen = st.multiselect('Aptaujas', dates[::-1], default=[dates[-1]], key=key+'dates_'+source)
            indices = [i for i, p in zip(indices, dates) if p in chosen]
        elif mode != modes[2]:
            indices = indices[-(12 if mode == modes[0] else 24):]
    else:
        cols[-1].caption('Periods · ' + dates[0])
    metric = metrics[q]
    answers = []
    if metric['question']:
        st.caption(metric['question'])
    if metric['answers']:
        left, right = st.columns([1, 2]) if metric['index'] else (None, st)
        percent = not metric['index'] or left.radio('Rādītājs', ['Atbildes · %', 'Indekss'], horizontal=True,
                                                   key=key+'kind') == 'Atbildes · %'
        if percent:
            answers = right.multiselect('Atbildes · %' if not metric['index'] else 'Atbildes',
                                        metric['answers'], default=metric['answers'][:1], key=key+'ans_'+q,
                                        help='Atlasot vairākas atbildes, redzams to kopējais īpatsvars.')
            if not answers:
                st.info('Izvēlieties vismaz vienu atbildi.')
                return
    if not indices:
        st.info('Atlasiet vismaz vienu aptauju.')
        return
    return q, source, indices, answers, caption(q), manual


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


def explorer(data, key, provide=None, authorize=None):
    import streamlit as st
    client = provide is None
    with st.container(border=True):
        picked = pick_metric(st, data, key)
        if not picked:
            return
        q, source, indices, answers, name, manual = picked
    with st.container(key='group_layout_'+key):
        left, right = st.columns([1, 1.6], gap='medium')
    st.html("""<style>
        [class*="st-key-group_layout_"] {container-type:inline-size}
        @container (max-width: 860px) {
          [class*="st-key-group_layout_"] > div[data-testid="stHorizontalBlock"] {flex-wrap:wrap}
          [class*="st-key-group_layout_"] > div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]
          {width:100%;flex:1 1 100%;min-width:100%}
        }
        </style>""")
    with left, st.container(border=True):
        filters = pick_groups(st, data['dimensions'], key)
    if len(filters)==2 and all(set(filters[0].get(k, [])) == set(filters[1].get(k, []))
                               for k in set(filters[0]) | set(filters[1])):
        right.info('Abas grupas ir vienādas. Mainiet A vai B grupas nosacījumus.')
        return
    rows = results(data, indices, q, answers, filters, provide)
    labels = [letter+' · '+describe(f) for letter, f in zip('AB', filters)]
    composite = bool(data['metrics'][q]['members'])
    unit = '%' if answers else 'Indekss'
    title = name + (' · ' + ' + '.join(answers) + ' (%)' if answers else '' if composite else ' · Indekss')
    method = METHODS.get(source, source)
    with right, st.container(border=True):
        st.subheader(title, anchor=False)
        st.caption(method+' · '+rows[-1]['period']+' · '+('Svērti dati' if rows[-1]['weighted'] else 'Nesvērti dati'))
        show_cards(st, rows, labels, unit, composite)
        if client:
            st.caption('Rezultāti ar mazāk nekā 30 respondentiem netiek rādīti.')
        elif any(0 < r['n'] < MIN_N for r in rows):
            st.warning('Dažos periodos n < 30. Mazas grupas rezultāti nav pietiekami droši secinājumiem.')
        if not any(r['value'] is not None for r in rows):
            st.info('Šai atlasei nav pieejamu rezultātu. Noņemiet kādu filtru vai paplašiniet periodu.')
            return
        if len(indices)>1:
            st.html(trend_html(rows, index=True, colors=dict(zip('AB', COLORS)), height=220,
                               series_names=labels, observed_only=manual))
        else:
            bars = []
            for j, r in enumerate(rows):
                if r['value'] is None:
                    continue
                scale = 1 if answers else .5
                pivot = 0 if answers else 50
                width = min(100 * scale, abs(r['value']) * scale)
                offset = pivot - width if r['value'] < 0 else pivot
                bars.append(f'<div style="display:flex;align-items:center;gap:14px;margin:12px 0">'
                            f'<b>{r["source"]}</b><div style="background:#EEF2F7;flex:1;position:relative;height:22px">'
                            f'<div style="position:absolute;left:{offset}%;width:{width}%;height:100%;background:{COLORS[j]}"></div>'
                            f'<div style="position:absolute;left:{pivot}%;height:100%;border-left:1px solid #718196"></div>'
                            f'</div><b style="min-width:36px">{_number(r["value"])}</b></div>')
            st.html(''.join(bars))
            st.caption('Datu avots: SKDS veiktas aptaujas')
        st.caption('n — nesvērtais atbilžu skaits.' if not composite else
                   'Min. n — mazākais nesvērtais atbilžu skaits starp indeksa jautājumiem.')
        with st.expander('Skaitļi un respondentu skaits pa periodiem'):
            table = []
            for r in rows:
                table.append({'Periods': r['period'], 'Grupa': r['source'],
                              unit: str(_number(r['value'])) if r['value'] is not None else '—',
                              'Min. n' if composite else 'n': str(r['n']) if r['n'] is not None else '—',
                              'Svērti dati': 'Jā' if r['weighted'] else 'Nē'})
            st.table(table, hide_index=True)
        def download():
            if authorize:
                authorize()
            return workbook(rows, labels, title, method, unit, composite)
        st.download_button('Lejupielādēt grafiku un datus · Excel', download,
                           'barometrs-grupas.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                           key=key+'excel', on_click='ignore')


def switch(st, key):
    return st.radio('Skats', ['Pārskats', 'Grupu analīze'], horizontal=True,
                    key=key+'view', help='Atlasiet respondentus vai salīdziniet divas grupas vienā grafikā.') == 'Grupu analīze'


def client_view(body, key, authorize=None):
    import streamlit as st
    html, payload = split_view(body)
    if payload and switch(st, key):
        explorer(thaw(payload), key, authorize=authorize)
        return None
    return html
