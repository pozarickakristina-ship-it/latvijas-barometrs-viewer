"""Native, editable XLSX charts; every source cell is on the dati worksheet."""
from io import BytesIO
import math
import re
import unicodedata
import xlsxwriter
from frozen_content import snapshot_exports

SOURCE_NOTE = 'Datu avots: SKDS veiktas aptaujas'
FONT = {'name': 'Arial', 'size': 12, 'color': '#000000'}
METHODS = {'WEB': 'Interneta aptauja', 'PAPI': 'Tiešās intervijas'}
PALETTE = ['#65B7A8', '#AED9CD', '#D7DEE6', '#EDB9C0', '#D98494', '#B9BDC4']

def ordinal(period):
    match = re.fullmatch(r'(\d{2})(?:[–-](\d{2}))?\.(\d{4})', period)
    if not match or not 1 <= int(match[2] or match[1]) <= 12:
        raise ValueError('Neatpazīts periods.')
    return int(match[3])*12 + int(match[2] or match[1])

def color_for(answer, position):
    text = ''.join(c for c in unicodedata.normalize('NFKD', answer.lower()) if not unicodedata.combining(c))
    if any(s in text for s in ('gruti', 'nezinu', 'nav atbildes')): return '#B9BDC4'
    if any(s in text for s in ('nepareiz', 'paslikt', 'neapmier', 'slikt')):
        return '#EDB9C0' if any(s in text for s in ('nedaudz', 'drizak')) else '#D98494'
    if any(s in text for s in ('pareiz', 'uzlab', 'apmier', 'lab')):
        return '#AED9CD' if any(s in text for s in ('nedaudz', 'drizak')) else '#65B7A8'
    return PALETTE[position % len(PALETTE)]

def matrix(item):
    rows = item['data']
    if not rows: raise ValueError('Grafikam nav datu.')
    answers = list(dict.fromkeys(r['answer'] for r in rows))
    sources = list(dict.fromkeys(r['source'] for r in rows))
    periods = sorted(set(r['period'] for r in rows), key=ordinal)
    keys = [(r['period'], r['source'], r['answer']) for r in rows]
    if len(set(keys)) != len(keys): raise ValueError('Grafika datos ir dublikāti.')
    for r in rows:
        if r['value'] is not None and (isinstance(r['value'], bool) or not isinstance(r['value'], (int,float)) or not math.isfinite(r['value'])):
            raise ValueError('Nederīga grafika vērtība.')
    if item.get('trend') and not item.get('compare'):
        present = set(map(ordinal, periods))
        for p in range(min(present), max(present)+1):
            if p not in present:
                year,month = divmod(p-1, 12)
                periods.append(f'{month+1:02d}.{year:04d}')
        periods.sort(key=ordinal)
    custom = item.get('colors', {})
    if item.get('index'):
        if len(answers) != 1: raise ValueError('Indeksa grafikā ir vairāki rādītāji.')
        lookup = {(r['period'],r['source']):r['value'] for r in rows}
        return periods, [METHODS.get(s,s) for s in sources], [[lookup.get((p,s)) for s in sources] for p in periods], [custom.get(s, '#3267A8' if s=='WEB' else '#9061A6') for s in sources]
    if len(sources) != 1: raise ValueError('Procentu grafikam vajadzīga viena metode.')
    colors = [custom.get(a, color_for(a,i)) for i,a in enumerate(answers)]
    lookup = {(r['period'],r['answer']):r['value'] for r in rows}
    if not item.get('trend') and not item.get('compare'):
        if len(periods) != 1: raise ValueError('Sadalījumam vajadzīgs viens periods.')
        return answers, ['Atbilžu īpatsvars'], [[lookup.get((periods[0],a))] for a in answers], colors
    return periods, answers, [[lookup.get((p,a)) for a in answers] for p in periods], colors

def frozen_excel(body, positions=None):
    payload = snapshot_exports(body)
    entries = payload['items']
    selected = list(range(len(entries))) if positions is None else list(positions)
    if not selected or any(type(i)!=int or not 0<=i<len(entries) for i in selected):
        raise ValueError('Izvēlieties pieejamu grafiku.')
    stream = BytesIO()
    with xlsxwriter.Workbook(stream, {'in_memory': True, 'strings_to_formulas': False, 'strings_to_urls': False}) as book:
        book.formats[0].set_font_name('Arial')
        title_fmt = book.add_format({'font_name':'Arial','bold':True,'font_size':16,'text_wrap':True})
        head_fmt = book.add_format({'font_name':'Arial','bold':True,'bg_color':'#E7EEF4','text_wrap':True})
        num_fmt = book.add_format({'font_name':'Arial','num_format':'0.00'})
        note_fmt = book.add_format({'font_name':'Arial','font_size':10,'font_color':'#536279'})
        sheets = [book.add_worksheet(f'Grafiks {n+1:02d}') for n in range(len(selected))]
        data = book.add_worksheet('dati'); data.freeze_panes(2,1)
        data.set_column(0,0,44); data.set_column(1,30,22)
        data.write(0,0,SOURCE_NOTE,note_fmt)
        cursor=2
        for sheet,position in zip(sheets,selected):
            item = entries[position]
            cats,names,values,colors = matrix(item)
            data.write(cursor,0,item['title'],title_fmt); cursor+=1
            data.write_row(cursor,0,['Periods / atbilde']+names,head_fmt)
            first=cursor+1; last=first+len(cats)-1
            for i,(cat,row) in enumerate(zip(cats,values)):
                data.write(first+i,0,cat)
                for j,value in enumerate(row): data.write(first+i,j+1,value,num_fmt)
            # Optional base sizes remain data, not cells under charts.
            cursor=last+2
            if any('base_n' in r or 'base_weight' in r for r in item['data']):
                data.write_row(cursor,0,['Periods','Metode','Atbilde','Nesvērtā bāze','Svērta bāze'],head_fmt); cursor+=1
                for r in item['data']:
                    data.write_row(cursor,0,[r['period'],METHODS.get(r['source'],r['source']),r['answer'],r.get('base_n'),r.get('base_weight')]);cursor+=1
                cursor+=1
            index=bool(item.get('index')); trend=bool(item.get('trend') or item.get('compare'))
            donut=not index and not trend and item.get('donut',False)
            chart=book.add_chart({'type':'line' if index else 'doughnut' if donut else 'column' if trend else 'bar', **({'subtype':'stacked'} if trend and not index else {})})
            step=item.get('label_step',1)
            if step not in (1,2,3,4,5): step=1
            actual=[i for i,row in enumerate(values) if any(v is not None for v in row)]
            visible=set(actual[::-1][::step])
            for j,name in enumerate(names):
                color=colors[j % len(colors)]
                labels={'value':True,'num_format':'0','font':FONT}
                if trend:
                    labels['custom']=[{} if i in visible and row[j] is not None else {'delete':True} for i,row in enumerate(values)]
                if donut: labels.update(category=True,separator='\n',position='best_fit',leader_lines=True)
                elif index: labels['position']='above'
                else: labels['position']='center' if trend else 'outside_end'
                series={'name':name,'categories':['dati',first,0,last,0], 'values':['dati',first,j+1,last,j+1], 'data_labels':labels}
                if index:
                    series.update(line={'color':color,'width':2},marker={'type':'circle','size':5,'border':{'color':color},'fill':{'color':color}})
                elif trend:
                    series.update(fill={'color':color},border={'none':True},gap=40)
                else:
                    series['points']=[{'fill':{'color':c},'border':{'none':True}} for c in colors]
                chart.add_series(series)
            chart.set_chartarea({'border':{'none':True},'fill':{'color':'#FFFFFF'}})
            chart.set_plotarea({'border':{'none':True}})
            chart.set_title({'name':item['title'],'name_font':dict(FONT,size=15)})
            chart.show_blanks_as('gap')
            if donut or not trend and not index: chart.set_legend({'none':True})
            else: chart.set_legend({'position':'right','font':dict(FONT,size=11)})
            if donut: chart.set_hole_size(55)
            else:
                chart.set_x_axis({'num_font':dict(FONT,size=11),'major_gridlines':{'visible':False}})
                chart.set_y_axis({'num_font':dict(FONT,size=11),'major_gridlines':{'visible':True,'line':{'color':'#E6ECF2'}}, **({'min':0,'max':100} if trend and not index else {})})
            chart.set_size({'width':max(1000,min(2400,len(cats)*46)) if trend or index else 1000,'height':580})
            sheet.hide_gridlines(2);sheet.set_column(0,15,12)
            sheet.insert_chart('A1',chart)
            sheet.write('A32',SOURCE_NOTE,note_fmt)
    return stream.getvalue()
