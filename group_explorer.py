"""Shared analysis view. The client only receives chart values, not the slice."""
import base64
import json
from hashlib import sha256
import zlib
from html import escape
from io import BytesIO

from trend_display import METHODS, _number, _period, trend_html, answer_color, ordered_answers, months, data_label, ALL, BASELINE

MARK = b'<!--rh-cuts-v1:'
MATRIX = 'Grupas × periodi'
LINES = 'Līnijas pa atbildēm'


def view_label(mode):
    # Keep stored view IDs compatible with already issued reports.
    return {'Kopējais atbilžu sadalījums':'Jaunākā aptauja',
            'Atbilžu dinamika':'Dinamika · stabiņi','Grupas rindās':'Dinamika · joslas',
            MATRIX:'Tabula pa atbildēm','Izvēlētās atbildes dinamika':'Atbilžu summa',
            'Izvēlētās atbildes':'Atbilžu summa'}.get(mode,mode)
MIN_N = 30
COLORS = ('#116B80', '#7551B3', '#B25525', '#287854', '#B23E70', '#45669F', '#986725', '#4E6072')


def ink(i):
    if i < len(COLORS):
        return COLORS[i]
    import colorsys
    return '#%02x%02x%02x' % tuple(round(c*255) for c in colorsys.hsv_to_rgb(i*.618 % 1,.67,.61))


def names_for(filters):
    short = [' · '.join((k+': ' if k.startswith(('Vēlēšanu apgabals','Reģions ar ')) else '')+
                        ', '.join(v) for k,v in group.items()) or ALL for group in filters]
    return [s if short.count(s)==1 else describe(f) for s,f in zip(short,filters)]


def matrix_labels(filters):
    """Only factor out conditions actually shared by every row, never the baseline."""
    if len(filters)<2:
        return '',{}
    common={k:v for k,v in filters[0].items() if all(set(f.get(k,[]))==set(v) for f in filters)}
    if not common:
        return '',{}
    varying=[{k:v for k,v in f.items() if k not in common} for f in filters]
    names=[name if f else 'Visa atlasītā grupa' for name,f in zip(names_for(varying),varying)]
    return describe(common),dict(zip(names_for(filters),names))

COMMON = ('Dzimums', 'Vecuma grupa', 'Reģions', 'Tautība (grupēta)', 'Tautība')


def group_colors(names):
    fixed={'Sievietes':'#B63159','Sieviete':'#B63159','Vīrieši':'#2361AB','Vīrietis':'#2361AB',ALL:BASELINE}
    extra=iter(ink(i) for i in range(len(names)))
    return {name:fixed[name] if name in fixed else next(extra) for name in names}


def dimension_title(name,titles):
    if name=='Tautība':return 'Tautība · detalizēti'
    if name=='Tautība (grupēta)':return 'Tautība · grupēta'
    return titles.get(name,name)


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
    from demographic_labels import normalize_saved
    return normalize_saved(json.loads(raw))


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
        for group, f in zip(names_for(filters),filters):
            value, n = point(combine(cells, dims, f), metric, q, answers, client)
            rows.append(dict(period=wave['period'], source=group, answer='Vērtība',
                             value=value, n=n, weighted=wave['weighted']))
    return rows


def compute(data, indices, filters, provide):
    """Scan a survey once for the whole report, independent of the chart count."""
    dims = list(data['dimensions']) if provide is None else list(dict.fromkeys(k for f in filters for k in f))
    samples = []
    for i in indices:
        wave = data['waves'][i]
        cells = wave['cells'] if provide is None else provide(i, dims)
        for group, f in zip(names_for(filters), filters):
            samples.append((dict(period=wave['period'], source=group, weighted=wave['weighted']),
                            combine(cells, dims, f)))
    return samples


def chart_item(samples, metric, q, percent, chosen, client, manual, separate=False):
    distribution = percent and not chosen
    # Never reorder metric['answers']: it indexes the saved aggregate vectors.
    series = ordered_answers(chosen) if separate else ordered_answers(metric['answers']) if distribution else ['Vērtība']
    rows = []
    for info, totals in samples:
        for answer in series:
            value, n = point(totals, metric, q, [answer] if distribution or separate else chosen, client)
            rows.append(dict(info, answer=answer, value=value, n=n))
    title = caption(q, metric)
    if percent:
        title += ' · ' + ('Atbildes' if separate else 'Atbilžu sadalījums' if distribution else ' + '.join(chosen)) + ' (%)'
    elif not metric['members']:
        title += ' · Indekss'
    return dict(rows=rows, title=title, unit='%' if percent else 'Indekss', composite=bool(metric['members']),
                distribution=distribution, manual=manual, q=q, percent=percent,separate=separate)


def workbook(rows, labels, title, method, unit, composite):
    return export_book([dict(rows=rows, title=title, unit=unit, composite=composite,
                             distribution=False, manual=True)], labels, method)


def export_book(items, labels, method):
    """Display and Excel use the same masked rows; no project lookup at download."""
    import xlsxwriter
    charts=[]
    for item in items:
        if not item.get('separate'):
            charts.append(item)
            continue
        for answer in ordered_answers(r['answer'] for r in item['rows']):
            charts.append(dict(item,title=item['title']+' · '+answer,
                               rows=[r for r in item['rows'] if r['answer']==answer]))
    items=charts
    buf = BytesIO()
    book = xlsxwriter.Workbook(buf, {'in_memory': True, 'strings_to_formulas': False,
                                    'strings_to_urls': False})
    book.formats[0].set_font_name('Arial')
    head = book.add_format(dict(font_name='Arial', bold=True, font_color='white', bg_color='#203047',text_wrap=True))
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
        for i, line in enumerate([title, method, " / ".join(item.get("labels",labels))]):
            front.write_string(i, 0, line, desc)
            front.set_row(i, 32 if len(line) < 160 else 70)
        periods = list(dict.fromkeys(r['period'] for r in rows)) if item['manual'] else months(rows)
        answers = ordered_answers(r['answer'] for r in rows)
        lookup = {(r['period'], r['source'], r['answer']): r for r in rows}
        stacked = item['distribution']
        line = len(periods)>1 and not stacked

        groups=list(dict.fromkeys(r['source'] for r in rows))
        series=answers if stacked else groups
        header=['Periods · grupa' if stacked else 'Periods','Svērti dati']
        if stacked:
            header+=answers+['n']
        else:
            for g in groups:
                header.extend([g+' · '+item['unit'],g+(' · min. n' if item['composite'] else ' · n')])
        data.write_row(cursor,0,header,head)
        data.set_row(cursor,46)
        first=cursor+1
        cats=[(p,g) for p in periods for g in (groups if stacked else [None])]
        last=cursor+len(cats)
        for i,(p,g) in enumerate(cats,first):
            data.write_string(i,0,p+' · '+g if stacked else p)
            r=lookup.get((p,g or groups[0],answers[0]))
            if r:
                data.write_string(i,1,'Jā' if r['weighted'] else 'Nē')
            for j,name in enumerate(series):
                col=2+j if stacked else 2+2*j
                row=lookup.get((p,g or name,name if stacked else answers[0]))
                value=row['value'] if row else None
                if value is not None:
                    data.write_number(i,col,value,num)
                if row and row['n'] is not None and (not stacked or not j):
                    data.write_number(i,2+len(series) if stacked else col+1,row['n'])
        if item.get('matrix'):
            for j in range(len(groups)):
                data.conditional_format(first,2+2*j,last,2+2*j,dict(type='2_color_scale',
                    min_type='num',min_value=0,min_color='#F3F8FB',
                    max_type='num',max_value=100,max_color='#67BCB0'))
        data.write_string(last+1,0,title+' · '+method)
        data.write_string(last+2,0,' / '.join(groups))
        cursor=last+4
        horizontal=item.get('row_view',False)
        chart=book.add_chart({'type':'bar' if horizontal else 'line' if line else 'column',**({'subtype':'stacked'} if stacked else {})})
        height=max(530,min(3600,110+len(cats)*36)) if horizontal else 530
        chart.set_size({'width':1200 if horizontal else max(860,min(2400,len(cats)*50)), 'height':height})
        chart.set_title({'name':title[:210],'name_font':{'name':'Arial','size':14}})
        if horizontal:
            chart.set_x_axis({'name':'%','num_format':'0','min':0,'max':100})
            chart.set_y_axis({'num_font':{'name':'Arial','size':10},'label_position':'low'})
        else:
            chart.set_y_axis({'name':item['unit'],'num_format':'0',**({'min':0,'max':100} if stacked or item.get('separate') else {})})
            chart.set_x_axis({'num_font':{'name':'Arial','rotation':-90 if len(cats)>6 else 0},'label_position':'low'})
        chart.set_legend({'position':'bottom','font':{'name':'Arial'}})
        chart.show_blanks_as('gap')
        for j in (reversed(range(len(series))) if stacked and not horizontal else range(len(series))):
            col=2+j if stacked else 2+2*j
            color=answer_color(series[j]) if stacked else group_colors(groups)[series[j]]
            ref=line and len(groups)>1 and series[j]==ALL
            style={'line':{'color':color,'width':1.8 if ref else 2},'marker':{'type':'square' if ref else 'circle','size':5,
                   'fill':{'color':color},'border':{'color':color}}} if line else {'fill':{'color':color},'gap':14}
            pos=('above' if j%2==0 else 'below') if line else 'center' if stacked else 'outside_end'
            fmt='[>=0.5]0;[>0]0.0;;' if item['unit']=='%' else '0;-0;;'
            chart.add_series(dict(name=series[j],categories=['dati',first,0,last,0],values=['dati',first,col,last,col],
                                  data_labels={'value':True,'num_format':fmt,
                                               'position':pos,'font':{'name':'Arial'}},**style))
        front.insert_chart(4,0,chart)
        front.write_string(6+height//20,0,'Datu avots: SKDS veiktas aptaujas',desc)
    book.close()
    return buf.getvalue()


def categories(options):
    return {f'{k}: {v}':{k:[v]} for k,values in options.items() for v in values}


def pick_groups(st, options, key, start, titles):
    names = [k for k in COMMON if options.get(k)] + [k for k in options if k not in COMMON and options[k]]
    root = key+'cut_'
    def reset():
        for k in list(st.session_state):
            if k.startswith(root):
                del st.session_state[k]
        st.session_state[root+'reset']=True
    initial = start.get('filters',[{}])
    presets = st.session_state.setdefault(key+'saved', [])
    seed = initial + [f for groups in start.get('overrides',{}).values() for f in groups]
    left,right=st.columns([5,1],vertical_alignment='bottom')
    picked = left.multiselect('Pazīmes pie grafikiem', names, key=root+'fields',
                               format_func=lambda k:dimension_title(k,titles),
                               placeholder='Visas pamata pazīmes · izvēlieties, lai saīsinātu sarakstu',
                               help='Šeit izvēlas pieejamās pazīmes, nevis respondentus. Detalizēto tautību var pievienot šeit.')
    right.button('Atiestatīt',key=key+'clear',on_click=reset)
    standard=[k for k in names if k!='Tautība' or 'Tautība (grupēta)' not in names
              or any(k in f for f in seed)]
    allowed = {k:options[k] for k in picked or names}
    options = {k:options[k] for k in picked or standard}
    values=categories(options)
    catalog={ALL:{},**values}
    for f in seed+presets:
        if f and all(k in allowed and set(vals).issubset(allowed[k]) for k,vals in f.items()):
            catalog.setdefault(describe(f),f)
    def remember():
        f={}
        for choice in st.session_state.get(root+'builder',[]):
            for k,vals in values[choice].items():
                f.setdefault(k,[]).extend(vals)
        if f:
            if f not in presets:
                presets.append(f)
            chosen=st.session_state.setdefault(root+'groups',[])
            if describe(f) not in chosen:
                st.session_state[root+'groups'] = chosen+[describe(f)]
            st.session_state[root+'builder']=[]
    col,add=st.columns([3,1],vertical_alignment='bottom')
    defaults=[describe(f) for f in initial if describe(f) in catalog] if initial!=[{}] else []
    selected = col.multiselect('Grupas visiem grafikiem',list(catalog),key=root+'groups',
                               format_func=lambda s:option_title(s,catalog,titles),
                               default=defaults if root+'groups' not in st.session_state and not st.session_state.get(root+'reset') else None,
                               placeholder='Visi respondenti',help='Katra izvēle ir atsevišķa grupa. Piemēram, atlasiet “Visi respondenti” un “Reģions: Rīga”.')
    with add.popover('Izveidot grupu',width='stretch'):
        st.markdown('**Apvienot vairākus nosacījumus**')
        st.caption('Piemēram: vīrieši, 18–24 gadi, Latgale. Vienas pazīmes vērtības apvieno, pārējiem nosacījumiem jāizpildās reizē.')
        builder = st.multiselect('Grupas nosacījumi',list(values),key=root+'builder',
                                 format_func=lambda s:option_title(s,catalog,titles),
                                 placeholder='Meklējiet pazīmi vai vērtību')
        st.button('Pievienot grupu',key=key+'save',on_click=remember,disabled=not builder)
    st.caption('Lai mainītu tikai vienu grafiku, izvēlieties grupas pie jautājuma. Katra grupa būs atsevišķa līnija vai stabiņš.')
    return [catalog[x] for x in selected if x in catalog] or [{}], catalog, picked, options, allowed


def option_title(s,catalog,titles):
    f=catalog.get(s,{})
    return ' · '.join(dimension_title(k,titles)+': '+', '.join(v) for k,v in f.items()) or s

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
            date_key=key+'dates_'+source
            chosen = st.multiselect('Aptaujas', dates[::-1], default=None if date_key in st.session_state else [dates[-1]], key=date_key)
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
    return source, indices, choices, manual or data.get('start',{}).get('manual',False)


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



def draw_item(st, item, method, key, authorize):
    rows=item['rows']
    dist=item['distribution']
    latest=rows[-1]['period']
    groups=list(dict.fromkeys(r['source'] for r in rows))
    palette=group_colors(groups)
    if not any(r['value'] is not None for r in rows):
        reason=('Šai atlasei nav datu vai ir mazāk nekā 30 atbilžu.' if any(r['n'] is None for r in rows)
                else 'Šajā atlasē nav derīgu atbilžu (n = 0).' if not any(r['n'] for r in rows)
                else 'Nav pieejamu rezultātu.')
        st.info(reason+' Noņemiet kādu nosacījumu vai izvēlieties citu periodu.')
        return
    from barometer_png import png_menu,single_html,row_html
    date=latest if rows[0]['period']==latest else rows[0]['period']+' – '+latest
    if item.get('matrix'):
        from barometer_png import matrix_html
        screen,html=matrix_html(rows,palette,item['manual'],*matrix_labels(item['groups']))
    elif item.get('separate'):
        from barometer_png import answer_lines
        screen,html=answer_lines(rows,palette,item['manual'])
    elif item.get('row_view'):
        html=row_html(rows,palette,item['manual'])
    elif rows[0]['period']!=latest:
        html=trend_html(rows,index=not dist,colors={} if dist else palette,
                        height=max(232,18*len(groups) if not dist else 232),observed_only=item['manual'],
                        series_names=None if dist else groups,groups=palette)
    else:
        html=single_html(item,palette)
    st.html(screen if item.get('matrix') or item.get('separate') else html)
    latest_rows={r['source']:r for r in rows if r['period']==latest}
    with st.expander('Skaitļi un respondentu skaits'):
        if any(r['n'] is None for r in rows):
            st.caption('— Nav datu vai mazāk nekā 30 atbilžu.')
        elif any(0 < r['n'] < MIN_N for r in rows):
            st.caption('Maza grupa (n < 30). Rezultāti jāinterpretē piesardzīgi.')
        if len(groups)==2 and not dist and not item.get('separate'):
            a,b=[r['value'] for r in latest_rows.values()]
            if a is not None and b is not None:
                unit='procentpunkti' if item['percent'] else 'indeksa punkti'
                diff=data_label(a-b) or '0'
                st.caption(latest+' · Starpība ('+groups[0]+' − '+groups[1]+'): '+diff+' '+unit)
        table=[]
        for r in rows:
            table.append({'Periods':r['period'], 'Grupa':r['source'],
                          **({'Atbilde':r['answer']} if dist or item.get('separate') else {}),
                          item['unit']:(data_label(r['value']) or '0') if r['value'] is not None else '—',
                          'Min. n' if item['composite'] else 'n':str(r['n']) if r['n'] is not None else '—',
                          'Svērti dati':'Jā' if r['weighted'] else 'Nē'})
        st.dataframe(table,hide_index=True,width='stretch')
    with st.container(horizontal=True,vertical_alignment='center'):
        download_button(st,[item],item['labels'],method,key,authorize,single=True)
        subtitle=method+' · '+date+(' · '+groups[0] if len(groups)==1 else '')
        png_menu(st,(html,item['title'],subtitle),key,authorize)


def report_rail(st, tag, links):
    st.html(f"""<style>
    .st-key-frame_{tag} [data-testid="stColumn"]:has(.st-key-rail_{tag}) {{
        position:sticky;top:4.1rem;align-self:flex-start;z-index:6;flex:0 0 115px;min-width:115px;}}
    .st-key-frame_{tag} [data-testid="stColumn"]:has(.st-key-rail_{tag}) + [data-testid="stColumn"] {{
        flex:1 1 0%;min-width:0;width:auto;}}
    .st-key-rail_{tag} nav {{background:#F1F5F9;border-radius:12px;padding:8px 6px;max-height:calc(100vh - 95px);
        overflow:auto;font:600 14px/1.35 Arial;display:flex;flex-direction:column;gap:2px}}
    .st-key-rail_{tag} nav a {{padding:7px 5px;text-decoration:none;color:#24527B;border-radius:6px;white-space:nowrap}}
    .st-key-rail_{tag} nav a:hover,.st-key-rail_{tag} nav a:focus {{background:#DCE8F3}}
    @media(max-width:1150px) {{
      .st-key-frame_{tag} [data-testid="stColumn"]:has(.st-key-rail_{tag}) {{flex:1 1 100%;min-width:100%}}
      .st-key-frame_{tag} [data-testid="stHorizontalBlock"]:has(.st-key-rail_{tag}) {{flex-wrap:wrap}}
      .st-key-rail_{tag} nav {{flex-direction:row;gap:6px;padding:3px}}
    }}</style>""")
    with st.container(key='frame_'+tag):
        left,right=st.columns([1,8])
        with left, st.container(key='rail_'+tag):
            st.html('<nav aria-label="Pārskata sadaļas">'+''.join(
                f'<a target="_self" href="#{tag}-{i}">{escape(text)}</a>' for i,text in links)+'</nav>')
    return right


def anchor(st,tag,idx,text):
    st.html(f'<div id="{tag}-{idx}" style="scroll-margin-top:125px;font:600 20px/1.3 Arial;color:#203047">{escape(text)}</div>')


def comparison_groups(options,axis,values,common):
    """Split the axis into separate series; union within, intersect across other fields."""
    if axis not in options or not set(values).issubset(options[axis]):
        raise ValueError('Pārbaudiet salīdzināmās grupas.')
    pool=categories({k:v for k,v in options.items() if k!=axis})
    shared={}
    for label in common:
        if label not in pool:
            raise ValueError('Pārbaudiet grupu nosacījumus.')
        for k,vs in pool[label].items():
            shared.setdefault(k,[]).extend(vs)
    return [{axis:[v],**shared} for v in values]


def combination_panel(st,key,q,dim,allowed,titles,local_key,selected,filters):
    root=key+'cut_mix_'+q+'_'
    panel=st.expander('Kombinēt pazīmes · veidot savu grupu',key=root+'open',on_change='rerun')
    # Mount fields only on first use; then keep them alive while editing other charts.
    if not panel.open and not st.session_state.get(root+'used'):
        return
    st.session_state[root+'used']=True
    with panel:
        st.caption('Pievienojiet tik pazīmju, cik vajag. Starp laukiem ir “un”, viena lauka vērtībām — “vai”. Lai salīdzinātu grupas, izvēlieties vairākas vērtības vienā laukā.')
        def title(k):
            return dimension_title(k,titles)
        common=['Dzimums','Vecuma grupa','Reģions','Nodarbinātības sektors',
                'Tautība (grupēta)' if 'Tautība (grupēta)' in allowed else 'Tautība','Pilsonība']
        fields=[k for k in common if k in allowed]
        if not fields:
            fields.append(dim)
        # Keep a stable order while the user changes quick filters.
        remaining=[k for k in allowed if k not in fields]
        if remaining:
            extra=st.multiselect('Pievienot citas pazīmes',remaining,key=root+'extra',
                                 format_func=title,placeholder='Piemēram, izglītība vai sarunvaloda')
            fields.extend(extra)
        chosen={}
        for offset in range(0,len(fields),2):
            for col,k in zip(st.columns(2),fields[offset:offset+2]):
                vs=col.multiselect(title(k),allowed[k],key=root+'by_'+k,placeholder='Visas vērtības')
                if vs:
                    chosen[k]=vs
        many=[k for k,v in chosen.items() if len(v)>1]
        split=None
        if many:
            split=st.radio('Kā veidot grupas?',many+[''],horizontal=True,
                           format_func=lambda k:('Salīdzināt: '+title(k)) if k else 'Apvienot vienā grupā',
                           key=root+'split')
        groups=[]
        if split:
            groups=comparison_groups(allowed,split,chosen[split],
                [f'{k}: {v}' for k,values in chosen.items() if k!=split for v in values])
        elif chosen:
            groups=[chosen]
        if groups:
            st.caption(f'Atlasītās pazīmes: {len(chosen)} · Grupas grafikā: {len(groups)}')
            shared,short=matrix_labels(groups)
            if shared:
                st.caption('Kopīgie nosacījumi · '+shared)
            st.html('<div style="display:flex;flex-wrap:wrap;gap:6px">'+''.join(
                '<span style="font:600 14px Arial;color:#17576A;background:#E6F3F3;border-radius:6px;padding:6px 10px">'+
                escape(short.get(name,name))+'</span>' for name in names_for(groups))+'</div>')
        def apply(append,everywhere=False):
            saved=st.session_state.setdefault(key+'saved',[])
            names=list(selected or [describe(f) for f in filters]) if append else []
            for f in groups:
                match=next((x for x in saved if x==f),None)
                if match is None:
                    saved.append(f)
                label=describe(match or f)
                if label not in names:
                    names.append(label)
            if everywhere:
                st.session_state[key+'cut_groups']=names
                st.session_state[key+'cut_reset']=True
                for widget in list(st.session_state):
                    if widget.startswith(key+'cut_local_'):
                        st.session_state[widget]=[]
            else:
                st.session_state[local_key]=names
        def clear():
            for k in list(st.session_state):
                if k.startswith(root+'by_') or k==root+'extra':
                    st.session_state[k]=[]
            st.session_state.pop(root+'split',None)
        x,y,all_charts,z=st.columns([1.2,1.6,1.4,1])
        x.button('Rādīt grafikā',on_click=apply,args=(False,),key=root+'show',
                 type='primary',disabled=not groups,width='stretch')
        y.button('Pievienot esošajām grupām',on_click=apply,args=(True,),key=root+'add',
                 disabled=not groups,width='stretch')
        all_charts.button('Rādīt visos grafikos',on_click=apply,args=(False,True),key=root+'all',
                          help='Aizstāj gan kopējo, gan atsevišķu grafiku grupu atlasi.',
                          disabled=not groups,width='stretch')
        z.button('Notīrīt laukus',on_click=clear,key=root+'clear',type='tertiary',width='stretch')


def chart_groups(st,key,q,metric,options,catalog,filters,initial,titles,allowed):
    """Direct series toggles. A local choice replaces the default, never filters the base."""
    root=key+'cut_'
    local_key=root+'local_'+q
    defaults=[describe(f) for f in initial if describe(f) in catalog]
    fields=list(options)
    if not fields:
        return []
    field,choices,more=st.columns([1.15,2.8,.85],vertical_alignment='center')
    dim=field.selectbox('Salīdzināt pēc',fields,key=root+'axis_'+q,
                        format_func=lambda k:dimension_title(k,titles),label_visibility='collapsed')
    with more.popover('Vairāk',width='stretch'):
        selected=st.multiselect('Grupas šim jautājumam' if not metric['members'] else 'Grupas šim indeksam',
                                list(catalog),default=defaults if local_key not in st.session_state else None,
                                key=local_key,format_func=lambda s:option_title(s,catalog,titles),
                                placeholder='Meklējiet vai pievienojiet grupu')
        st.caption('Ja šeit nekas nav izvēlēts, izmanto pārskata kopējo atlasi.')
    selected=[s for s in selected if s in catalog]
    labels={ALL:ALL,**{f'{dim}: {value}':value for value in options[dim]}}
    # Keep other series when adding a different characteristic (e.g. age and gender).
    inherited=[describe(f) for f in filters]
    effective=selected or (inherited if inherited!=[ALL] else [])
    active=[s for s in effective if s in labels]
    signature=sha256(json.dumps([dim,active]).encode()).hexdigest()[:10]
    widget=root+'toggle_'+q+'_'+signature
    def update():
        new=st.session_state[widget]
        keep=[s for s in effective if s not in labels or s in new]
        st.session_state[local_key]=keep+[s for s in new if s not in keep]
    kwargs=dict(default=active,format_func=labels.get,key=widget,on_change=update,label_visibility='collapsed')
    if len(labels)<=9 and sum(map(len,labels.values()))<=135:
        with choices.container(key='quick_'+sha256(widget.encode()).hexdigest()[:10]):
            st.pills('Rādīt grafikā',list(labels),selection_mode='multi',**kwargs)
    else:
        choices.multiselect('Rādīt grafikā',list(labels),placeholder='Pievienojiet vienu vai vairākas grupas',**kwargs)
    if len(allowed)>1:
        combination_panel(st,key,q,dim,allowed,titles,local_key,selected,filters)
    local=[catalog[x] for x in selected]
    groups=local or filters
    names=names_for(groups)
    colors=group_colors(names)
    prefix='Šajā grafikā' if local else 'Visā pārskatā'
    def remove(label):
        remaining=[s for s in (selected or inherited) if s!=label]
        st.session_state[local_key]=remaining or ([ALL] if inherited!=[ALL] else [])
    def clear():
        st.session_state[local_key]=[]
    if local:
        badge,back=st.columns([4,1],vertical_alignment='center')
        back.button('Atiestatīt',key=root+'undo_'+q,type='tertiary',on_click=clear,
                    help='Izmantot kopējo atlasi tikai šim grafikam')
    else:
        badge=st
    with badge.container(horizontal=True,vertical_alignment='center',gap='xxsmall'):
        st.markdown(prefix+' ·',width='content')
        styles=[]
        for label,name in zip(selected or inherited,names):
            color=colors[name]
            if name==ALL and len(names)==1:
                st.html(f'<span style="font:600 14px Arial;color:{color}">● {ALL}</span>',width='content')
                continue
            chip='remove_'+sha256((local_key+label).encode()).hexdigest()[:16]
            styles.append(f'.st-key-{chip} button {{background:{color}0F!important;color:{color}!important;'
                          f'border:1px solid {color}50!important;border-radius:20px;padding:3px 11px;min-height:30px}}'
                          f'.st-key-{chip} button:hover {{background:{color}22!important;border-color:{color}!important}}')
            st.button('● '+name+'  ×',key=chip,on_click=remove,args=(label,),type='tertiary',
                      help='Noņemt tikai šo grupu: '+name)
        if styles:
            st.html('<style>'+''.join(styles)+'</style>')
    return local


def explorer(data, key, provide=None, authorize=None, handoff=None):
    import streamlit as st
    client=provide is None
    tag='ga'+sha256(key.encode()).hexdigest()[:10]
    start=data.get('start',{})
    titles=data.get('titles',{})
    st.html(f"""<style>
    .st-key-filter_{tag} [data-testid="stVerticalBlock"] {{gap:0.6rem;}}
    .st-key-frame_{tag} [data-tag],.st-key-filter_{tag} [data-tag] {{background-color:#156477!important;color:white!important}}
    .st-key-frame_{tag} button[data-variant="pills"][aria-pressed="true"] {{
        background-color:#E4F0F6!important;color:#205775!important;border-color:#427E9F!important}}
    </style>""")
    with st.container(border=True,key='filter_'+tag):
        anchor(st,tag,'filters','Atlase visam pārskatam')
        source,indices,choices,manual=choose_scope(st,data,key)
        filters,catalog,picked,dimensions,allowed=pick_groups(st,data['dimensions'],key,start,titles)
        default_view='Kopējais atbilžu sadalījums'
        if len(indices)>1 and any(p for _,p in choices):
            view_key=key+'all_views'
            def apply_view():
                st.session_state[key+'prefer_all']=True
                for q,p in choices:
                    if p:
                        st.session_state.pop(key+'view_'+q,None)
            options=[default_view,'Atbilžu dinamika','Grupas rindās',MATRIX,LINES]
            initial=[start.get('views',{}).get(q,default_view) for q,p in choices if p]
            default_view=st.radio('Procentu grafiki visā pārskatā',options,
                                  index=1 if not start else max(range(len(options)),key=lambda i:initial.count(options[i])),
                                  key=view_key,horizontal=True,on_change=apply_view,format_func=view_label,
                                  help='Pie katra jautājuma grafika veidu var mainīt atsevišķi.')
    if not indices or not choices:
        st.info('Izvēlieties vismaz vienu aptauju un grafiku.')
        return
    method=METHODS.get(source,source)
    periods=[data['waves'][i]['period'] for i in indices]
    dates=periods[0] if len(periods)==1 else periods[0]+' – '+periods[-1]
    metrics=data['metrics']
    ids=list(dict.fromkeys(q for q,_ in choices))
    links=[('filters','↑ Atlase'),('results','Kopsavilkums'),('excel','Excel')]
    for q in ids:
        short=q.split('_')[-1].upper() if q.startswith('barometer_n') else {
            'barometer_overall':'Kopējais','barometer_present':'Tagadne','barometer_future':'Nākotne'}.get(q,metrics[q]['name'])
        links.append((ids.index(q),short))
    body=report_rail(st,tag,links)
    with body:
        anchor(st,tag,'results','Kopsavilkums')
        st.caption(method+' · '+dates)
        st.write(' · '.join(names_for(filters)))
        summary=st.container()
        actions=st.container()
        notice=st.empty()
        items,answers,overrides,views=[],{},{},{}
        cache={}
        reset=st.session_state.get(key+'cut_reset')
        for i,q in enumerate(ids):
            m=metrics[q]
            kinds=[p for p in (True,False) if (q,p) in choices]
            with st.container(border=True):
                anchor(st,tag,i,caption(q,m))
                if m['question']:
                    st.caption(m['question'])
                initial=start.get('overrides',{}).get(q,[]) if not reset else []
                local=chart_groups(st,key,q,m,dimensions,catalog,filters,initial,titles,allowed)
                if local:
                    overrides[q]=local
                groups=local or filters
                token=json.dumps(groups,sort_keys=True)
                if token not in cache:
                    cache[token]=compute(data,indices,groups,provide)
                samples=cache[token]
                if True in kinds:
                    modes=['Kopējais atbilžu sadalījums']
                    if len(indices)>1:
                        modes+=['Atbilžu dinamika','Grupas rindās',MATRIX,LINES,'Izvēlētās atbildes dinamika']
                    else:
                        modes+=[MATRIX,'Izvēlētās atbildes']
                    default=start.get('views',{}).get(q)
                    default=default if default in modes else modes[-1] if start.get('answers',{}).get(q) else default_view
                    if st.session_state.get(key+'prefer_all'):
                        default=default_view
                    views[q]=st.radio('Procentu grafiks',modes,horizontal=True,key=key+'view_'+q,format_func=view_label,
                                      index=modes.index(default),label_visibility='collapsed')
                    if views[q] in (MATRIX,LINES):
                        ordered=ordered_answers(m['answers'])
                        prior=start.get('answers',{}).get(q,[]) if start.get('views',{}).get(q) in (MATRIX,LINES) else []
                        chosen_each=st.multiselect('Atbildes atsevišķi',ordered,key=key+'each_'+q,
                                      default=prior if set(prior)!=set(ordered) else [],
                                      placeholder='Visas atbildes · izvēlieties, lai rādītu tikai dažas',
                                      help='Katra atbilde redzama atsevišķi. Notīriet izvēli, lai redzētu visas.')
                        answers[q]=chosen_each or ordered
                    elif views[q]==modes[-1]:
                        ordered=ordered_answers(m['answers'])
                        answers[q]=st.multiselect('Atbildes · %',ordered,key=key+'ans_'+q,
                                                  default=(start.get('answers',{}).get(q) if start.get('views',{}).get(q) not in (MATRIX,LINES) else None) or ordered[:1],
                                                  help='Vairāku izvēlēto atbilžu īpatsvari tiek summēti.')
                for col, percent in zip(st.columns(len(kinds)),kinds):
                    chosen=answers.get(q,[]) if percent else []
                    recent=percent and views[q]==modes[0]
                    if percent and views[q]==modes[-1] and not chosen:
                        col.info('Izvēlieties vismaz vienu atbildi.')
                        continue
                    separate=percent and views[q] in (MATRIX,LINES)
                    item=chart_item(samples[-len(groups):] if recent else samples,m,q,percent,chosen,client,manual,separate)
                    item['labels']=[describe(f) for f in groups]
                    item['row_view']=percent and (views[q]=='Grupas rindās' or (recent and len(groups)>1))
                    item['matrix']=percent and views[q]==MATRIX
                    if item['matrix']:
                        item['groups']=groups
                    if recent:
                        item['title']+=' · '+periods[-1]
                    elif percent and not chosen:
                        item['title']=caption(q,m)+' · '+views[q]+' (%)'
                    items.append(item)
                    with col:
                        heading=(view_label(views[q]) if separate or not chosen else ' + '.join(chosen))+' · %' if percent else 'Indekss'
                        st.markdown('**'+heading+'** · '+(periods[-1] if recent else dates))
                        draw_item(st,item,method,key+'xlsx_'+q+str(percent),authorize)
        with summary:
            summary_rows=[]
            for item in items:
                if item['percent']:
                    continue
                row={'Indekss':caption(item['q'],metrics[item['q']])}
                for r in item['rows']:
                    if r['period']==periods[-1]:
                        row[r['source']]=(data_label(r['value']) or '0') if r['value'] is not None else '—'
                summary_rows.append(row)
            if summary_rows:
                with st.expander('Visi atlasītie indeksi · '+periods[-1]):
                    st.dataframe(summary_rows,hide_index=True,width='stretch')
        if not any(r['value'] is not None for t in items for r in t['rows']):
            notice.info('Šai atlasei nav pieejamu rezultātu. Paplašiniet periodu vai noņemiet kādu filtru.')
        elif not client and any(0<r['n']<MIN_N for t in items for r in t['rows']):
            notice.warning('Dažos periodos n < 30. Mazas grupas rezultāti nav pietiekami droši secinājumiem.')
        with actions:
            st.html(f'<div id="{tag}-excel" style="scroll-margin-top:125px"></div>')
            st.caption('n — nesvērtais atbilžu skaits. Kopējiem indeksiem rāda mazāko jautājumu bāzi.'+
                       (' Rezultātus ar n < 30 nerāda.' if client else ''))
            download_button(st,items,[],method,key+'all_excel',authorize)
            if handoff and items and len(items)==len(choices):
                handoff(dict(source=source,periods=periods,choices=choices,filters=filters,overrides=overrides,
                             fields=picked,views=views,answers=answers,manual=manual))

def switch(st, key, active=False):
    return st.radio('Skats', ['Pārskats', 'Grupu analīze'], horizontal=True, index=int(active),
                    key=key+'view', help='Grupu analīzē vienreiz izvēlieties filtrus visam pārskatam.') == 'Grupu analīze'


def client_view(body, key, authorize=None,original_excel=None):
    import streamlit as st
    html, payload = split_view(body)
    if payload:
        data = thaw(payload)
        if switch(st, key, active=bool(data.get('start'))):
            if original_excel and b'<!--rh-excel-v1:' in html:
                def original():
                    if authorize:authorize()
                    return original_excel(html)
                st.download_button('Sākotnējais pārskats · Excel',original,'latvijas-barometrs.xlsx',
                                   'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                                   key=key+'original',on_click='ignore',
                                   help='Visi autora iekļautie grafiki par visu piešķirto periodu, bez jūsu izmaiņām.')
            explorer(data, key, authorize=authorize)
            return None

    return html
