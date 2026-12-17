"""On-demand images of the chart already rendered for this report, including its full scroll width."""
import base64
from html import escape, unescape
import re
import textwrap
import xml.etree.ElementTree as ET

from trend_display import ALL, METHODS, answer_color, data_label, ordered_answers

NOTE = 'Datu avots: SKDS veiktas aptaujas'
IMAGE = re.compile(r'src="data:image/svg\+xml;base64,([A-Za-z0-9+/=]+)"')


def label(x, y, value, size=14, bold=False, ink='#203047'):
    weight='bold' if bold else 'normal'
    return f'<text x="{x}" y="{y}" fill="{ink}" font-size="{size}" font-weight="{weight}">{escape(str(value))}</text>'


def single_html(item, palette):
    """The same labelled bars are used on screen and in the image."""
    rows=item['rows']
    dist=item['distribution']
    groups=list(palette)
    values={(r['source'],r['answer']):r['value'] for r in rows}
    lines=[]
    y=4
    for a in ordered_answers(r['answer'] for r in rows):
        if dist:
            for part in textwrap.wrap(a,66):
                y+=20
                lines.append(label(2,y,part,16,True))
            y+=5
        for g in groups:
            v=values[g,a]
            named=not dist or len(groups)>1
            color=answer_color(a) if dist and not named else palette[g]
            left=214 if named else 2
            span=524-left
            pivot=left if item['percent'] else left+span/2
            width=min(abs(v or 0),100)*span/(100 if item['percent'] else 200)
            x=pivot-width if v and v<0 else pivot
            parts=textwrap.wrap(g,23) if named else []
            h=max(28,len(parts)*18+6)
            mid=y+h/2
            for i,part in enumerate(parts):
                lines.append(label(1,y+17+i*18,part,15,g==ALL,palette[g]))
            lines.extend([f'<rect x="{left}" y="{mid-8}" width="{span}" height="16" fill="#EBF0F6"/>',
                          f'<rect x="{x}" y="{mid-8}" width="{width}" height="16" fill="{color}"/>',
                          f'<path d="M{pivot},{mid-9}v18" stroke="#8594A5"/>',
                          label(535,mid+5,data_label(v) if v is not None else '—',15,True)])
            y+=h
        y+=8
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="590" height="{y}" viewBox="0 0 590 {y}" font-family="Arial">'+''.join(lines)+'</svg>'
    return ('<img alt="Grupu salīdzinājums" style="width:100%;height:auto" src="data:image/svg+xml;base64,'+
            base64.b64encode(svg.encode()).decode()+'"><small>'+NOTE+'</small>')


def row_html(rows,palette,manual):
    """Keep long group names horizontal and use colour only for answers in the bars."""
    from trend_display import months,legend
    answers=ordered_answers(r['answer'] for r in rows)
    colors=[answer_color(a) for a in answers]
    values={(r['period'],r['source'],r['answer']):r['value'] for r in rows}
    periods=list(dict.fromkeys(r['period'] for r in rows)) if manual else months(rows)
    lines=[]
    y=0
    for p in reversed(periods):
        if len(periods)>1:
            lines.extend([f'<rect width="600" height="29" y="{y}" rx="4" fill="#EBF1F6"/>',label(10,y+20,p,16,True)])
            y+=34
        if not any((p,g,answers[0]) in values for g in palette):
            lines.append(label(10,y+18,'Nav datu'))
            y+=32
            continue
        for g,ink in palette.items():
            lines.append(f'<circle cx="10" cy="{y+12}" r="5" fill="{ink}"/>')
            for part in textwrap.wrap(g,59):
                lines.append(label(23,y+17,part,16,True,ink))
                y+=20
            nums=[values.get((p,g,a)) for a in answers]
            if None in nums or not 99.5<=sum(nums)<=100.5:
                lines.append(label(23,y+17,'Nav datu'))
                y+=33
                continue
            y+=5
            x=4
            small=[]
            for v,c in zip(nums,colors):
                w=592*v/sum(nums)
                if v>0:
                    lines.append(f'<rect x="{x}" y="{y}" width="{w}" height="31" fill="{c}"/>')
                    num=escape(data_label(v))
                    if w>=10*len(num)+6:
                        lines.append(f'<text x="{x+w/2}" y="{y+21}" text-anchor="middle" fill="#000000" font-weight="bold" font-size="16">{num}</text>')
                    else:
                        small.append((x+w/2,num))
                x+=w
            if g==ALL:
                lines.append(f'<rect x="4" y="{y}" width="592" height="31" fill="none" stroke="{ink}" stroke-width="1"/>')
            y+=31
            last=-30
            for i,(center,num) in enumerate(small):
                pos=min(574-46*(len(small)-1-i),max(last+46,center))
                lines.append(f'<path d="M{center} {y} L{pos} {y+8}" stroke="#587086"/>')
                lines.append(f'<text x="{pos}" y="{y+23}" text-anchor="middle" font-size="15" font-weight="bold">{num}</text>')
                last=pos
            y+=38 if small else 12
        y+=5
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="600" height="{y}" viewBox="0 0 600 {y}" font-family="Arial">'+''.join(lines)+'</svg>'
    return ('<div style="overflow:auto;max-height:420px;scrollbar-color:#8194AB #EDF1F6" tabindex="0">'
            '<img alt="Atbilžu sadalījums pa grupām" style="width:100%;min-width:440px;height:auto" src="data:image/svg+xml;base64,'+
            base64.b64encode(svg.encode()).decode()+'"></div>'+legend(answers,colors)+'<small>'+NOTE+'</small>')


def png_bytes(html,title,subtitle,transparent=False):
    import vl_convert as vl
    root=ET.fromstring(base64.b64decode(IMAGE.search(html)[1],validate=True))
    _,_,w,h=map(float,root.attrib['viewBox'].split())
    if len(root) and root[0].tag.endswith('rect') and root[0].get('fill','').upper()=='#FFFFFF':
        root.remove(root[0])
    if len(root)>=2 and root[-1].text==NOTE and root[-2].get('height')=='26':
        root.remove(root[-2])
    width=int(max(630,w)+48)
    parts=[]
    y=8
    for value,step,size in [(title,26,19),(subtitle,20,14)]:
        for part in textwrap.wrap(value,max(24,(width-48)//(size*2//3))):
            y+=step
            parts.append(label(24,y,part,size,size==19))
    y+=12
    root.set('x',str((width-w)/2))
    root.set('y',str(y))
    parts.append(ET.tostring(root,encoding='unicode'))
    y+=int(h)+10
    for color,text in re.findall(r'background:(#[A-Fa-f0-9]{6})"></span>([^<]+)</div>',html):
        parts.append(f'<rect x="24" y="{y+3}" width="12" height="12" rx="2" fill="{color}"/>')
        for part in textwrap.wrap(unescape(text),(width-75)//10):
            parts.append(label(44,y+15,part,14,part==ALL))
            y+=20
    if NOTE not in ''.join(root.itertext()):
        y+=24
        parts.append(label(24,y,NOTE,12,False,'#536279'))
    height=y+18
    bg='' if transparent else '<rect width="100%" height="100%" fill="white"/>'
    svg=(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" font-family="Arial">'
         +bg+''.join(parts)+'</svg>')
    # Keep very long time series within the renderer's bitmap and memory limits.
    scale=min(3,15500/max(width,height),(14000000/(width*height))**.5)
    return vl.svg_to_png(svg.replace('font-family="Arial"','font-family="Liberation Sans"'),scale=scale)


def frozen_chart(body,entries,selected):
    """Exclude table-only index rows; they have no paired chart in a one-wave report."""
    positions=[i for i,e in enumerate(entries) if e.get('trend') or not e.get('index')]
    if selected not in positions:
        return None
    html=body.decode('utf-8')
    images=list(IMAGE.finditer(html))
    if len(images)!=len(positions):
        return None
    i=positions.index(selected)
    e=entries[selected]
    rows=e['data']
    dates=list(dict.fromkeys(r['period'] for r in rows))
    methods=list(dict.fromkeys(METHODS.get(r['source'],r['source']) for r in rows))
    subtitle=' · '.join(methods+[dates[0] if len(dates)==1 else dates[0]+' – '+dates[-1]])
    fragment=html[images[i].start():images[i+1].start() if i+1<len(images) else len(html)]
    from trend_display import saved_trend
    return saved_trend(e) or fragment,e['title'],subtitle


def focus_chart(st,chart,key,authorize=None):
    """Enlarge only the already rendered chart. Never request another report slice."""
    @st.dialog('Grafiks',width='large')
    def show():
        if authorize:
            try:
                authorize()
            except Exception:
                st.error('Pārskats nav pieejams. Atveriet saiti vēlreiz.')
                return
        html,title,subtitle=chart
        source=IMAGE.search(html)[1]
        svg=ET.fromstring(base64.b64decode(source,validate=True))
        _,_,width,height=map(float,svg.attrib['viewBox'].split())
        from chart_zoom import focus_component
        colors=re.findall(r'background:(#[A-Fa-f0-9]{6})"></span>([^<]+)</div>',html)
        st.html("""<style>
        div[role="dialog"]:has(.st-key-rh_zoom) {width:98vw!important;max-width:98vw!important;
            height:96dvh!important;max-height:96dvh!important;margin:2dvh auto!important;background:white}
        </style>""")
        with st.container(key='rh_zoom'):
            focus_component()(key=key+'_detail',data=dict(
                title=title,subtitle=subtitle,image=source,width=width,height=height,
                legend=[(color,unescape(name)) for color,name in colors],
                note=NOTE if NOTE not in ''.join(svg.itertext()) else ''))
    show()


def png_menu(st,chart,key,authorize=None):
    if not chart:return
    if st.button('Palielināt',icon=':material/open_in_full:',key=key+'_zoom',
                 help='Atvērt vienu grafiku pa visu ekrānu'):
        focus_chart(st,chart,key,authorize)
    def download(transparent):
        if authorize:authorize()
        return png_bytes(*chart,transparent=transparent)
    with st.popover('PNG',icon=':material/image:',help='Saglabāt visu grafiku kā attēlu'):
        for transparent,title in [(False,'Balts fons'),(True,'Caurspīdīgs fons')]:
            st.download_button(title,lambda t=transparent:download(t),
                               file_name='barometrs-'+('caurspidigs' if transparent else 'balts')+'.png',
                               mime='image/png',key=key+'_png_'+str(transparent),on_click='ignore')


def matrix_html(rows,palette,manual,shared='',short=None):
    """Sticky table in the report, matching scalable chart in focus mode and PNG."""
    from trend_display import months
    dates=list(dict.fromkeys(r['period'] for r in rows)) if manual else months(rows)
    values={(r.get('answer','Vērtība'),r['source'],r['period']):r['value'] for r in rows}
    hint='Tumšāks tonis — lielāks īpatsvars. Tukšs lauks — 0. Svītra — nav pieejamu datu.'
    cell=102 if any(len(p)>7 for p in dates) else 76
    width=228+cell*len(dates)
    svg=[]
    y=0
    for part in textwrap.wrap(shared,width=max(28,width//9)):
        y+=19
        svg.append(label(8,y,part,14,False,'#43556C'))
    svg.append(label(8,y+24,'Grupa',15,True))
    screen=['''<style>
    .rh-matrix {max-height:405px;overflow:auto;scrollbar-color:#879BAC #EDF2F6}
    .rh-matrix table {width:100%;border-spacing:0;border-collapse:separate!important;font:14px Arial}
    .rh-matrix table :is(th,td) {border:1px solid white!important;text-align:center;padding:9px 6px}
    .rh-matrix table th {background:#EEF3F8;color:#28445D;font-size:13px;white-space:nowrap;position:sticky;top:0;z-index:2}
    .rh-matrix table :is(th,td):first-child {text-align:left;left:0;position:sticky;min-width:132px;max-width:215px;
        overflow-wrap:anywhere;white-space:normal;z-index:1;box-shadow:2px 0 4px #43556C13}
    .rh-matrix table th:first-child {z-index:3}
    .rh-matrix table td {font-weight:600;color:#142E41;line-height:1.35}
    .rh-matrix table tr.rh-answer td:first-child {position:static;background:#E5EDF5;padding:6px 0;overflow:visible}
    .rh-answer div {position:sticky;left:0;padding:0 6px;width:fit-content;max-width:275px;color:#294961}
    </style><div class="rh-matrix" dir="rtl" tabindex="0"><table dir="ltr"><thead><tr><th>Grupa</th>''']
    if shared:
        screen.insert(0,f'<div style="font:14px/1.45 Arial;color:#43556C;padding:6px 0 10px">{escape(shared)}</div>')
    for i,p in enumerate(dates):
        screen.append(f'<th>{escape(p)}</th>')
        svg.append(f'<text x="{228+(i+.5)*cell}" y="{y+24}" font-size="14" font-weight="bold" fill="#28445D" text-anchor="middle">{escape(p)}</text>')
    y+=39
    screen.append('</tr></thead><tbody>')
    for answer in ordered_answers(r.get('answer','Vērtība') for r in rows):
        if answer!='Vērtība':
            screen.append(f'<tr class="rh-answer"><td colspan="{len(dates)+1}"><div>{escape(answer)}</div></td></tr>')
            svg.append(f'<rect y="{y}" width="{width}" height="31" rx="3" fill="#E5EDF5"/>')
            svg.append(label(8,y+21,answer,15,True))
            y+=33
        for g,ink in palette.items():
            name_bg='#EAF0F7' if g==ALL else '#F7F9FC'
            name=(short or {}).get(g,g)
            screen.append(f'<tr><td style="background:{name_bg};color:{ink}">{escape(name)}</td>')
            parts=textwrap.wrap(name,23)
            h=max(44,19*len(parts)+14)
            svg.append(f'<rect y="{y}" width="226" height="{h-2}" rx="3" fill="{name_bg}"/>')
            for j,part in enumerate(parts):
                svg.append(label(8,y+h/2+5+(j-(len(parts)-1)/2)*19,part,14,True,ink))
            for i,p in enumerate(dates):
                value=values.get((answer,g,p))
                num='—' if value is None else data_label(value)
                bg='#ECEFF3' if value is None else '#%02x%02x%02x'%tuple(
                    round(a+(b-a)*min(1,max(0,value/100))) for a,b in [(243,103),(248,188),(251,176)])
                x=228+i*cell
                screen.append(f'<td style="background:{bg}">{escape(num)}</td>')
                svg.append(f'<rect x="{x}" y="{y}" width="{cell-2}" height="{h-2}" rx="3" fill="{bg}"/>')
                svg.append(f'<text x="{x+cell/2}" y="{y+h/2+5}" font-size="16" text-anchor="middle" fill="#142E41" font-weight="bold">{escape(num)}</text>')
            screen.append('</tr>')
            y+=h
    screen.append(f'</tbody></table></div><div style="font:13px/1.5 Arial;color:#475C70;padding:8px 0">{hint}</div><small>{NOTE}</small>')
    for part in textwrap.wrap(hint,max(30,width//8)):
        y+=20
        svg.append(label(8,y,part,13))
    graphic=f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{y+6}" viewBox="0 0 {width} {y+6}" font-family="Arial">'+''.join(svg)+'</svg>'
    return ''.join(screen),'<img src="data:image/svg+xml;base64,'+base64.b64encode(graphic.encode()).decode()+'">'



def answer_lines(rows,palette,manual):
    """One scale and one scroll position for all selected answer panels."""
    from trend_display import trend_html,legend
    answers=ordered_answers(r['answer'] for r in rows)
    charts=[]
    for answer in answers:
        sub=[r for r in rows if r['answer']==answer]
        chart=trend_html(sub,index=True,colors=palette,observed_only=manual,groups=palette,
                         series_names=list(palette),bounds=(0,100),height=164)
        charts.append((answer,'#234862',chart))
    return stacked_panels(charts,legend(palette,palette.values()))


def group_distributions(rows,palette,manual,shared='',short=None):
    """Align the same waves even when a group has no reportable base for a month."""
    from trend_display import trend_html,legend,months
    answers=ordered_answers(r['answer'] for r in rows)
    visible={r['period'] for r in rows if r['value'] is not None}
    gaps=set(r['period'] for r in rows) if manual else set(months(rows))
    charts=[]
    for group,ink in palette.items():
        sub=[r for r in rows if r['source']==group]
        chart=trend_html(sub,observed_only=manual,shared_gaps=gaps-visible,height=max(142,len(answers)*26))
        charts.append(((short or {}).get(group,group),ink,chart))
    return stacked_panels(charts,legend(answers,[answer_color(a) for a in answers]),shared)


def stacked_panels(charts,key,shared=''):
    panels=[]
    screen=[]
    y=0
    for name,ink,chart in charts:
        root=ET.fromstring(base64.b64decode(IMAGE.search(chart)[1]))
        width=int(root.get('width'))
        height=int(root.get('height'))
        if not screen and shared:
            for part in textwrap.wrap(shared,width=max(26,width//9)):
                y+=20
                panels.append(label(8,y,part,14,True))
            y+=10
        minimum=min(width,410) if width<=520 else width
        screen.append(f'<div dir="ltr" style="min-width:{minimum}px;max-width:{max(width,640)}px;margin:0 auto 6px">'
                      '<div style="background:#EDF3F8;position:sticky;top:0;z-index:1;padding:6px 0">'
                      f'<div style="position:sticky;left:0;width:fit-content;max-width:290px;padding:0 10px;color:{ink};font:600 15px Arial">'
                      f'{escape(name)}</div></div><img alt="Dinamika · {escape(name)}" style="display:block;width:100%;height:auto" '
                      f'src="data:image/svg+xml;base64,{IMAGE.search(chart)[1]}"></div>')
        parts=textwrap.wrap(name,width=max(25,width//10))
        band=10+19*len(parts)
        panels.append(f'<rect y="{y}" width="{width}" height="{band}" rx="4" fill="#EDF3F8"/>')
        for i,part in enumerate(parts):
            panels.append(label(10,y+20+i*19,part,15,True,ink))
        root.set('y',str(y+band+3))
        panels.append(ET.tostring(root,encoding='unicode'))
        y+=height+band+10
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{y}" viewBox="0 0 {width} {y}" font-family="Arial">'+''.join(panels)+'</svg>'
    footer=key+'<small>'+NOTE+'</small>'
    display=('<div dir="rtl" style="overflow:auto;max-height:510px;scrollbar-color:#879BAC #EDF2F6" tabindex="0">'
             +''.join(screen)+'</div>'+footer)
    if shared:
        display=f'<div style="font:14px/1.6 Arial;color:#294961;margin-bottom:6px">{escape(shared)}</div>'+display
    return display,'<img src="data:image/svg+xml;base64,'+base64.b64encode(svg.encode()).decode()+'">'+footer
