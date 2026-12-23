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
            'Atbilžu dinamika':'Dinamika pa grupām','Grupas rindās':'Dinamika · joslas',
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


def filter_signature(f):
    return tuple(sorted((k,tuple(sorted(v))) for k,v in f.items()))


def group_catalog(options,filters):
    """Offer prior combinations first, once per set of conditions."""
    values=categories(options)
    catalog={ALL:{}}
    seen={filter_signature({})}
    for f in filters:
        sig=filter_signature(f)
        if sig not in seen and all(k in options and v and set(v).issubset(options[k]) for k,v in f.items()):
            catalog[describe(f)]=f
            seen.add(sig)
    catalog.update(values)
    return catalog


def name_keys(filters,catalog):
    lookup={filter_signature(f):k for k,f in catalog.items()}
    return list(dict.fromkeys(lookup[s] for f in filters if (s:=filter_signature(f)) in lookup))


def set_report_groups(state,root):
    # A new report-wide selection explicitly replaces all question overrides.
    state[root+'reset']=True
    for k in list(state):
        if k.startswith(root+'local_'):
            del state[k]


def pick_groups(st, options, key, start, titles):
    root=key+'cut_'
    state=st.session_state
    options={k:options[k] for k in dict.fromkeys((*COMMON,*options)) if options.get(k)}
    initial=start.get('filters') or [{}]
    seed=initial+[f for groups in start.get('overrides',{}).values() for f in groups]
    saved=state.setdefault(key+'saved',[])
    pending=state.pop(root+'pending',None)
    if pending:
        target,groups=pending
        valid=group_catalog(options,saved+groups)
        saved[:]=[f for f in valid.values() if len(f)>1 or any(len(v)>1 for v in f.values())]
    catalog=group_catalog(options,saved+seed)
    if pending:
        names=name_keys(groups,catalog)
        if target:
            state[root+'local_'+target]=names
        else:
            set_report_groups(state,root)
            state[root+'groups']=names
    def select(names):
        set_report_groups(state,root)
        state[root+'groups']=names
    def changed():
        set_report_groups(state,root)
    group_key=root+'groups'
    if group_key in state:
        valid=[x for x in state[group_key] if x in catalog]
        if valid!=state[group_key]:
            state[group_key]=valid
    defaults=name_keys(initial,catalog) if initial!=[{}] else []
    local_count=sum(bool(state[k]) for k in state if k.startswith(root+'local_'))
    if not state.get(root+'reset'):
        local_count+=sum(bool(v) for q,v in start.get('overrides',{}).items() if root+'local_'+q not in state)
    if local_count:
        st.caption(f'Atsevišķa atlase: {local_count} · Mainot kopējo atlasi, tā aizstās arī atsevišķo.')
    st.markdown('**Respondentu grupas** · Izvēlieties gatavas grupas vai apvienojiet pazīmes ar “Veidot grupu”.')
    left,right=st.columns([3.5,1.2],vertical_alignment='bottom')
    selected=left.multiselect('Grupas visiem grafikiem',list(catalog),key=group_key,
                default=None if group_key in state else defaults,
                format_func=lambda s:option_title(s,catalog,titles),on_change=changed,
                placeholder='Visi respondenti · meklējiet gatavu grupu',
                help='Katra izvēle ir atsevišķa grupa. Lai apvienotu pazīmes vienā grupā, spiediet “Veidot grupu”.')
    filters=[catalog[x] for x in selected if x in catalog] or [{}]
    if filters!=[{}]:
        st.success(f'Piemērots visam pārskatam · Grupu skaits: {len(filters)}'+(' · Izņēmumi: '+str(local_count) if local_count else ''))
    history=state.setdefault(root+'history',[])
    if filters!=[{}]:
        history[:]=[filters]+[g for g in history if g!=filters][:3]
    if right.button('Veidot grupu',icon=':material/add:',type='primary',key=key+'create_group',width='stretch') or state.pop(key+'open_builder',False):
        state[root+'building']=True
        state[root+'serial']=state.get(root+'serial',0)+1
        state[root+'building_id']=state[root+'serial']
    if state.get(root+'building'):
        with st.container(border=True):
            group_dialog(st,key,options,titles,catalog,filters)
    with st.container(horizontal=True,vertical_alignment='center',gap='small'):
        st.caption('Ātrā izvēle',width='content')
        st.button(ALL,key=key+'clear',on_click=select,args=([],),disabled=filters==[{}] and not local_count)
        for k in ('Dzimums','Tautība (grupēta)','Reģions'):
            if k in options and 1<len(options[k])<=8:
                names=[f'{k}: {v}' for v in options[k]]
                title=' / '.join(options[k]) if len(names)==2 else dimension_title(k,titles)
                st.button(title,key=root+'quick_'+k,on_click=select,args=(names,),
                          help='Salīdzināt visā pārskatā: '+', '.join(options[k]))
        recent=[g for g in history if g!=filters and len(name_keys(g,catalog))==len(g)]
        if recent:
            with st.popover('Nesenās atlases',icon=':material/history:'):
                for i,groups in enumerate(recent):
                    st.button(' / '.join(names_for(groups)),key=root+'recent_'+str(i),on_click=select,
                              args=(name_keys(groups,catalog),),width='stretch')
    return filters,catalog,options


def option_title(s,catalog,titles):
    f=catalog.get(s,{})
    if len(f)>1 or any(len(v)>1 for v in f.values()):
        return names_for([f])[0]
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



def latest_comparison(rows, palette, filters):
    """Align the same answer across groups. Use only already released values."""
    period=rows[-1]['period']
    cells={(r['source'],r['answer']):r for r in rows if r['period']==period}
    answers=list(dict.fromkeys(a for _,a in cells))
    shared,short=matrix_labels(filters)
    out=['''<style>
    .rh-pct{overflow:auto;background:white;border-radius:10px;border:1px solid #DCE7EF}
    .rh-pct table{width:100%;border-collapse:separate!important;border-spacing:0;font:14px/1.35 Arial;color:#19354B}
    .rh-pct :is(th,td){padding:10px!important;border:0!important;border-bottom:1px solid #E6EDF3!important;text-align:center;min-width:100px;max-width:205px;overflow-wrap:anywhere}
    .rh-pct th{background:#F1F6FA;font-weight:600}
    .rh-pct tr>:first-child{position:sticky;left:0;min-width:145px;background:#F7FAFC;text-align:left;z-index:1}
    .rh-pct small{display:block;color:#52667A;font-size:13px;font-weight:400}
    .rh-pct i{display:block;height:6px;border-radius:5px}
    .rh-pct td>i{background:#EAF0F5;margin-top:5px}
    </style><div class="rh-pct" tabindex="0"><table><thead><tr><th>''',
         escape(shared or 'Grupa'),'</th>']
    out.extend('<th>'+escape(a if a!='Vērtība' else 'Īpatsvars')+'</th>' for a in answers)
    out.append('</tr></thead><tbody>')
    for g,color in palette.items():
        n=cells[g,answers[0]]['n']
        base='n = '+str(n) if n is not None else 'Nav datu vai n < 30'
        out.append(f'<tr><th style="color:{color}">● {escape(short.get(g,g))}<small>{base}</small></th>')
        for a in answers:
            v=cells[g,a]['value']
            if v is None:
                out.append('<td>—</td>')
            else:
                value=escape(data_label(v) or '0')
                out.append(f'<td><b>{value}%</b><i><i style="width:{max(0,min(100,v)):.4f}%;background:{color}"></i></i></td>')
        out.append('</tr>')
    if len(palette)==2:
        first,second=palette
        out.append('<tr><th>Starpība, pp<small>1. grupa − 2. grupa</small></th>')
        for a in answers:
            x,y=(cells[g,a]['value'] for g in palette)
            delta='—'
            if x is not None and y is not None:
                d=round(x-y,10)
                delta=('+' if d>0 else '')+(data_label(d) or '0')
            out.append('<td>'+escape(delta)+'</td>')
        out.append('</tr>')
    return ''.join(out)+'</tbody></table></div>'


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
    if item['percent'] and len(groups)>1:
        st.caption('Grupu salīdzinājums · '+latest+' · Katrai grupai sava bāze. Joslu skala 0–100%.')
        st.html(latest_comparison(rows,palette,item.get('groups',[])))
    date=latest if rows[0]['period']==latest else rows[0]['period']+' – '+latest
    if item.get('matrix'):
        from barometer_png import matrix_html
        screen,html=matrix_html(rows,palette,item['manual'],*matrix_labels(item['groups']))
    elif item.get('panels'):
        from barometer_png import group_distributions
        screen,html=group_distributions(rows,palette,item['manual'],*matrix_labels(item['groups']))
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
    st.html(screen if item.get('matrix') or item.get('separate') or item.get('panels') else html)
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
    }}
    @media(max-width:1060px) {{
      .st-key-frame_{tag} [class*="st-key-duo_"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{
         flex:1 1 100%;min-width:100%;
      }}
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


def group_dialog(st,key,options,titles,catalog,filters,q=None,local=None):
    """Draft inside a dialog. Only a confirmed selection can change chart calculations."""
    root=key+'cut_'
    state=st.session_state
    if q:
        state[root+'serial']=state.get(root+'serial',0)+1
    draft=root+'draft_'+str(state[root+('serial' if q else 'building_id')])+'_'
    def editor():
        target=None
        if q:
            short=q.split('_')[-1].upper() if q.startswith('barometer_n') else 'šim indeksam'
            target=st.radio('Kur rādīt?', ['',q],index=int(bool(local)),horizontal=True,key=draft+'scope',
                            format_func=lambda k:'Tikai '+short if k else 'Visā pārskatā')
        current=local if target and local else filters
        ready='Gatavās grupas'
        create='Veidot grupu'
        mode=st.segmented_control('Grupu izvēle',[ready,create],default=ready if q else create,
                                  key=draft+'mode',label_visibility='collapsed',required=True)
        if mode==ready:
            names=st.multiselect('Salīdzināt grupas',list(catalog),key=draft+'names_'+(target or 'all'),
                    default=name_keys(current,catalog) if current!=[{}] else [],
                    format_func=lambda s:option_title(s,catalog,titles),placeholder='Visi respondenti',
                    help='Katra izvēle ir atsevišķa grupa. Kombinācijai izvēlieties “Veidot grupu”.')
            groups=[catalog[x] for x in names] or [{}]
        else:
            group_fields=['Tautība' if 'Tautība' in options else 'Tautība (grupēta)',
                          'Vecuma grupa','Reģions','Dzimums']
            fields=[k for k in group_fields if k in options]
            if not fields:fields=list(options)[:4]
            other=[k for k in options if k not in fields]
            def field(k):
                return dimension_title(k,titles)
            st.caption('Vienai grupai aizpildiet vairākus laukus, piemēram, latvieši · 18–24 gadi · Latgale. Tukšs lauks neierobežo atlasi.')
            templates=[k for k,f in catalog.items() if len(f)>1 or any(len(v)>1 for v in f.values())]
            if templates:
                def copy_fields():
                    base=catalog.get(state[draft+'copy'],{})
                    state[draft+'extra']=[k for k in other if k in base]
                    for k in options:
                        if k in base or draft+'by_'+k in state:
                            state[draft+'by_'+k]=list(base.get(k,[]))
                st.selectbox('Izmantot grupu kā paraugu', ['']+templates,key=draft+'copy',on_change=copy_fields,
                             format_func=lambda k:option_title(k,catalog,titles) if k else 'Sākt ar tukšiem laukiem')
            chosen={}
            def inputs(keys):
                for i in range(0,len(keys),2):
                    for col,k in zip(st.columns(2),keys[i:i+2]):
                        values=col.multiselect(field(k),options[k],key=draft+'by_'+k,placeholder='Visi')
                        if values:chosen[k]=values
            inputs(fields)
            if other:
                extra=st.multiselect('Papildu pazīmes',other,format_func=field,key=draft+'extra',
                                     placeholder='Meklēt un pievienot pazīmi')
                inputs(extra)
            many=[k for k,v in chosen.items() if len(v)>1]
            split=None
            if many:
                split=st.radio('Kā salīdzināt?',many+[''],horizontal=True,key=draft+'split',
                        format_func=lambda k:'Atsevišķi · '+field(k) if k else 'Apvienot vienā grupā')
                if len(many)>1:
                    st.caption('Pārējās viena lauka vērtības apvieno, piemēram, 18–24 vai 25–34.')
            groups=([chosen] if chosen else []) if not split else comparison_groups(
                 options,split,chosen[split],[f'{k}: {v}' for k,vs in chosen.items() if k!=split for v in vs])
            choices=['Rādīt tikai izveidotās','Pievienot esošajām' if current!=[{}] else 'Salīdzināt ar visiem respondentiem']
            if groups and st.radio('Esošās grupas',choices,horizontal=True,key=draft+'add',
                       label_visibility='collapsed')==choices[1]:
                groups=current+groups
        draft_catalog=group_catalog(options,list(catalog.values())+groups)
        groups=[draft_catalog[x] for x in name_keys(groups,draft_catalog)]
        scope='Tikai '+short if target else 'Visi grafiki'
        if groups:
            shared,short_names=matrix_labels(groups)
            names=names_for(groups)
            swatches=group_colors(names)
            chips=''.join(f'<span style="background:white;border:1px solid #D4E1EA;padding:6px 11px;border-radius:16px;color:{swatches[n]}">● {escape(short_names.get(n,n))}</span>' for n in names)
            st.html(f'<div style="font:600 15px/1.5 Arial;color:#183852;background:#EFF5F9;padding:12px 16px;border-radius:10px">'
                    f'{escape(scope)} · Grupu skaits: {len(groups)}'
                    + ('<div style="font-weight:400">Kopīgie nosacījumi: '+escape(shared)+'</div>' if shared else '')
                    +f'<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px">{chips}</div></div>')
        else:
            st.caption('Šeit būs redzamas izveidotās grupas pirms piemērošanas.')
        action='Rādīt tikai '+short if target else 'Rādīt visos grafikos'
        if st.button(action,key=draft+'apply',type='primary',disabled=not groups,width='stretch'):
            state[root+'building']=False
            state[root+'pending']=(target,groups)
            st.rerun()
    if q:
        st.dialog('Respondentu grupas',width='large')(editor)()
    else:
        def cancel():
            state[root+'building']=False
        st.button('Aizvērt bez izmaiņām',key=draft+'cancel',on_click=cancel,type='tertiary')
        editor()


def chart_groups(st,key,q,metric,options,catalog,filters,initial,titles):
    local_key=key+'cut_local_'+q
    selected=[v for v in st.session_state.get(local_key,name_keys(initial,catalog)) if v in catalog]
    local=[catalog[x] for x in selected]
    inherited=name_keys(filters,catalog)
    groups=local or filters
    names=names_for(groups)
    colors=group_colors(names)
    prefix=('Tikai šim indeksam' if metric['members'] else 'Tikai šim jautājumam') if local else 'Visā pārskatā'
    def remove(label):
        remaining=[s for s in (selected or inherited) if s!=label]
        st.session_state[local_key]=remaining or ([ALL] if inherited!=[ALL] else [])
    def clear():
        st.session_state[local_key]=[]
    with st.container(horizontal=True,vertical_alignment='center',gap='xxsmall'):
        if st.button('Mainīt grupas',key=key+'edit_'+q,icon=':material/tune:'):
            group_dialog(st,key,options,titles,catalog,filters,q,local)
        if local:
            st.button('Kā pārskatā',key=key+'cut_undo_'+q,type='tertiary',on_click=clear)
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
                      help='Noņemt šajā grafikā: '+name)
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
    [data-testid="stDialog"]:has([class*="st-key-{key}cut_draft_"]) [data-tag],
    [data-testid="stDialog"]:has([class*="st-key-{key}cut_draft_"]) button[kind="primary"],
    .st-key-filter_{tag} button[kind="primary"] {{background:#126678!important;border-color:#126678!important;color:white!important}}
    .st-key-frame_{tag} [data-tag],.st-key-filter_{tag} [data-tag] {{background-color:#156477!important;color:white!important}}
    .st-key-frame_{tag} button[kind="primary"] {{background:#126678!important;border-color:#126678!important}}
    .st-key-frame_{tag} :is(button[data-variant="pills"][aria-pressed="true"],button[role="radio"][aria-checked="true"]) {{
        background-color:#E4F0F6!important;color:#205775!important;border-color:#427E9F!important}}
    .st-key-frame_{tag} [role="radio"][aria-checked="true"] p {{color:#185F72!important}}
    </style>""")
    with st.container(border=True,key='filter_'+tag):
        anchor(st,tag,'filters','Atlase visam pārskatam')
        source,indices,choices,manual=choose_scope(st,data,key)
        filters,catalog,dimensions=pick_groups(st,data['dimensions'],key,start,titles)
        default_view='Kopējais atbilžu sadalījums'
        if len(indices)>1 and any(p for _,p in choices):
            view_key=key+'all_views'
            def apply_view():
                st.session_state[key+'prefer_all']=True
                for q,p in choices:
                    if p:
                        st.session_state.pop(key+'view_'+q,None)
            options=[default_view,'Atbilžu dinamika','Stabiņi pa periodiem','Grupas rindās',MATRIX,LINES]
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
                local=chart_groups(st,key,q,m,dimensions,catalog,filters,initial,titles)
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
                        modes+=['Atbilžu dinamika','Stabiņi pa periodiem','Grupas rindās',MATRIX,LINES,'Izvēlētās atbildes dinamika']
                    else:
                        modes+=[MATRIX,'Izvēlētās atbildes']
                    default=start.get('views',{}).get(q)
                    default=default if default in modes else modes[-1] if start.get('answers',{}).get(q) else default_view
                    if st.session_state.get(key+'prefer_all'):
                        default=default_view
                    view,detail=st.columns([1,2.4],vertical_alignment='center')
                    views[q]=view.selectbox('Procentu grafiks',modes,key=key+'view_'+q,format_func=view_label,
                                            index=modes.index(default))
                    if views[q]=='Atbilžu dinamika':
                        prior=start.get('answers',{}).get(q,[]) if start.get('views',{}).get(q)==views[q] else []
                        focus=detail.pills('Salīdzināt atbildi', ['']+ordered_answers(m['answers']),
                                 format_func=lambda a:a or 'Visas atbildes',required=True,
                                 default=prior[0] if prior else '',key=key+'focus_'+q)
                        if focus:
                            answers[q]=[focus]
                    elif views[q] in (MATRIX,LINES):
                        ordered=ordered_answers(m['answers'])
                        prior=start.get('answers',{}).get(q,[]) if start.get('views',{}).get(q) in (MATRIX,LINES) else []
                        chosen_each=detail.multiselect('Atbildes atsevišķi',ordered,key=key+'each_'+q,
                                      default=prior if set(prior)!=set(ordered) else [],
                                      placeholder='Visas atbildes · izvēlieties, lai rādītu tikai dažas',
                                      help='Katra atbilde redzama atsevišķi. Notīriet izvēli, lai redzētu visas.')
                        answers[q]=chosen_each or ordered
                    elif views[q]==modes[-1]:
                        ordered=ordered_answers(m['answers'])
                        answers[q]=detail.multiselect('Atbildes · %',ordered,key=key+'ans_'+q,
                                                  default=(start.get('answers',{}).get(q) if start.get('views',{}).get(q) not in (MATRIX,LINES) else None) or ordered[:1],
                                                  help='Vairāku izvēlēto atbilžu īpatsvari tiek summēti.')
                area=st.container(key='duo_'+tag+'_'+str(i))
                panes=[area.container() for _ in kinds] if len(groups)>1 else area.columns(len(kinds))
                for col, percent in zip(panes,kinds):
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
                    item['panels']=percent and views[q]=='Atbilžu dinamika' and not chosen and len(groups)>1
                    if percent:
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
                             fields=[],views=views,answers=answers,manual=manual))

def switch(st, key, active=False):
    def launch():
        st.session_state[key+'view']='Grupu analīze'
        st.session_state[key+'open_builder']=True
    selected=st.radio('Skats', ['Pārskats', 'Grupu analīze'], horizontal=True, index=int(active),
                    key=key+'view', help='Grupu analīzē vienreiz izvēlieties filtrus visam pārskatam.') == 'Grupu analīze'
    if not selected:
        st.button('Veidot grupu',icon=':material/group_add:',type='primary',key=key+'launch',on_click=launch)
        st.caption('Apvienojiet pazīmes vienā grupā vai salīdziniet vairākas grupas procentos.')
    return selected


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

