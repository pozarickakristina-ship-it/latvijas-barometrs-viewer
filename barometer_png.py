"""On-demand images of the chart already rendered for this report, including its full scroll width."""
import base64
from html import escape, unescape
import re
import textwrap
import xml.etree.ElementTree as ET

from trend_display import ALL, METHODS, answer_color, data_label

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
    for a in dict.fromkeys(r['answer'] for r in rows):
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
    answers=list(dict.fromkeys(r['answer'] for r in rows))
    colors=[answer_color(a) for a in answers]
    values={(r['period'],r['source'],r['answer']):r['value'] for r in rows}
    periods=list(dict.fromkeys(r['period'] for r in rows)) if manual else months(rows)
    lines=[]
    y=0
    for p in reversed(periods):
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
                lines.append(f'<rect x="4" y="{y}" width="592" height="31" fill="none" stroke="{ink}" stroke-width="2"/>')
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
    return fragment,e['title'],subtitle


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
        st.html("""<style>
        div[role="dialog"]:has(.rh-full-chart) {width:98vw!important;max-width:98vw!important;
            height:96dvh!important;max-height:96dvh!important;margin:2dvh auto!important;background:white}
        .rh-full-chart {font:14px Arial;color:#24374C}
        .rh-full-chart .rh-scroll {overflow:auto;max-height:calc(96dvh - 260px);
            min-height:130px;scrollbar-color:#8194AB #EDF1F6}
        .rh-full-chart .rh-key {display:flex;flex-wrap:wrap;gap:6px 20px;margin-top:12px}
        .rh-full-chart .rh-key span {display:flex;align-items:center;gap:7px}
        .rh-full-chart .rh-key i {flex:none;width:12px;height:12px;border-radius:3px}
        </style>""")
        st.html('<div style="font:600 19px Arial;color:#10263F">'+escape(title)+'</div>'
                '<div style="font:14px Arial;color:#43556C;padding-top:5px">'+escape(subtitle)+'</div>')
        scales=['Ietilpināt','75%','100%','125%','150%','200%']
        zoom=st.segmented_control('Mērogs',scales,default='100%',key=key+'_scale',label_visibility='collapsed')
        # 100% fills the available page for a short graph, preserving long charts' natural size.
        if not zoom or zoom==scales[0]:
            size='width:100%;height:auto;max-height:calc(96dvh - 265px);object-fit:contain'
        else:
            ratio=int(zoom[:-1])/100
            natural=max(width,min(width*500/height,1050))
            size=f'width:max({natural*ratio:.1f}px,{ratio*100:.1f}%);max-width:none;height:auto'
        colors=re.findall(r'background:(#[A-Fa-f0-9]{6})"></span>([^<]+)</div>',html)
        legend=''.join(f'<span><i style="background:{color}"></i>{escape(unescape(name))}</span>' for color,name in colors)
        st.html(f'<div class="rh-full-chart"><div class="rh-scroll" tabindex="0" dir="rtl">'
                f'<img dir="ltr" alt="{escape(title)}" style="display:block;margin:auto;{size}" '
                f'src="data:image/svg+xml;base64,{source}"></div><div class="rh-key">{legend}</div>'
                f'<small>{NOTE if NOTE not in "".join(svg.itertext()) else ""}</small></div>')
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
