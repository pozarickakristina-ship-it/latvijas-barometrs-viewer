"""Presentation of frozen monthly aggregates. No database or project dependencies."""
import base64
from decimal import Decimal, ROUND_HALF_UP
from html import escape
import math
import re
import textwrap
import unicodedata

METHODS = {'WEB':'Interneta aptauja', 'PAPI':'Tiešās intervijas'}
LINES = {'WEB':'#3267A8', 'PAPI':'#9061A6'}
ALL = 'Visi respondenti'
BASELINE = '#596F87'
PASTEL = {'#087F73':'#65B7A8', '#58A494':'#AED9CD', '#BAC3CF':'#D7DEE6',
          '#D17F8A':'#EDB9C0', '#B84457':'#D98494', '#969BA3':'#B9BDC4'}


def answer_rank(answer):
    """Order the Barometer scale for display, independently of storage and scoring."""
    s = ''.join(c for c in unicodedata.normalize('NFD',answer.casefold()) if not unicodedata.combining(c))
    if any(w in s for w in ('gruti','nezinu','nav atbildes')): return 3
    if any(w in s for w in ('viduvej','nemain','nebus main','neitral','ne pozitiv')): return 2
    soft = 'nedaudz' in s or 'drizak' in s
    if any(w in s for w in ('nepareiz','neapmier','negativ','slikt','paslikt')):
        return 4 if soft else 5
    if any(w in s for w in ('pareiz','apmier','pozitiv','lab','uzlab')):
        return 1 if soft else 0
    return None


def ordered_answers(values):
    names=list(dict.fromkeys(values))
    ranks={name:answer_rank(name) for name in names}
    if None in ranks.values():
        return names
    return sorted(names,key=ranks.get)


def answer_color(answer):
    rank=answer_rank(answer)
    if rank is None:return '#A0B1C6'
    return ('#65B7A8','#AED9CD','#D7DEE6','#B9BDC4','#EDB9C0','#D98494')[rank]


def color(key, custom, index=False):
    default = LINES.get(key,'#3267A8') if index else answer_color(key)
    value = custom.get(key,default)
    return value if isinstance(value,str) and re.fullmatch('#[0-9a-fA-F]{6}',value) else default


def legend(names, colors):
    # Sibling of the scroller: always visible, even at the newest end of a long series.
    return ('<div class="trend-legend" style="display:grid;gap:4px;padding:4px 0;font:14px/1.35 Arial;color:#34435A">' +
            ''.join('<div style="display:flex;align-items:center;gap:8px;'+('font-weight:700;color:'+BASELINE if name==ALL else '')+'"><span style="flex:none;width:12px;'
                    'height:12px;border-radius:3px;background:'+c+'"></span>'+escape(name)+'</div>'
                    for name,c in zip(names,colors))+'</div>')


def _period(p):
    m = re.fullmatch(r'(\d{2})(?:[–-](\d{2}))?\.(\d{4})',p)
    if not m or not 1<=int(m[1])<=int(m[2] or m[1])<=12: raise ValueError('Nederīgs periods.')
    return int(m[3])*12+int(m[2] or m[1])-1


def months(rows):
    actual = {r['period'] for r in rows}
    keys = sorted(actual,key=lambda p:(_period(p),p))
    covered = set()
    for p in keys:
        if len(p)>7:
            covered.update(range(_period(p)-int(p[3:5])+int(p[:2]),_period(p)))
    found = set(map(_period,keys))
    if max(found)-min(found)>2400: raise ValueError('Pārāk garš periods.')
    for k in range(min(found),max(found)+1):
        if k not in found and k not in covered:
            keys.append(f'{k%12+1:02d}.{k//12:04d}')
    return sorted(keys,key=_period)


def _number(value):
    return int(Decimal(str(value)).quantize(Decimal('1'),rounding=ROUND_HALF_UP))


def data_label(value):
    if value is None or value == 0:
        return ''
    if abs(value)<.5:
        n = Decimal(str(value)).quantize(Decimal('0.1'),rounding=ROUND_HALF_UP)
        return str(n).replace('.',',') if n else ('<0,1' if value>0 else '−<0,1')
    return str(_number(value))


def label_centers(targets,points,segments,top,bottom):
    """Place a column of labels in order, avoiding markers and nearby line segments."""
    if not targets:return []
    low,high=math.ceil(top-7),math.floor(bottom+6)
    step=18
    # Occluding a data point is worse than a line or an offset from the point.
    blocked=[0]*(high-low+2)
    for a,b,penalty in [(p-12,p+12,10000000) for p in points]+[
            (min(a,b)-8,max(a,b)+8,450) for a,b in segments]:
        left=max(low,math.ceil(a))
        right=min(high,math.floor(b))
        if left<=right:
            blocked[left-low]+=penalty
            blocked[right-low+1]-=penalty
    for j in range(1,len(blocked)):
        blocked[j]+=blocked[j-1]
    costs=[0]*(high-low+1)
    parents=[]
    for i,target in enumerate(targets):
        best=float('inf')
        parent=-1
        links=[]
        next_costs=[]
        for j in range(len(costs)):
            if j>=step and costs[j-step]<best:
                parent,best=j-step,costs[j-step]
            delta=j+low-target
            next_costs.append((best if i else 0)+blocked[j]+delta*delta+(30 if delta>0 else 0))
            links.append(parent)
        costs=next_costs
        parents.append(links)
    j=min(range(len(costs)),key=costs.__getitem__)
    result=[]
    for links in reversed(parents):
        result.append(low+j)
        j=links[j]
    return result[::-1]


def trend_html(rows, *, index=False, colors=None, label_step=1, height=240, paired=False,
               series_names=None, observed_only=False, groups=None, bounds=None, shared_gaps=None):
    sources = list(dict.fromkeys(r['source'] for r in rows))
    answers = ordered_answers(r['answer'] for r in rows)
    series = sources if index else answers
    palette = {s:color(s,colors or {},index) for s in series}
    periods = list(dict.fromkeys(r['period'] for r in rows)) if observed_only else months(rows)
    lookup = {(r['source'],r['period'],r['answer']):r['value'] for r in rows}
    if len(lookup)!=len(rows): raise ValueError('Grafika datos ir dublikāti.')
    def values(s,p):
        nums = [lookup.get((s,p,a)) for a in answers]
        if any(v is None or not math.isfinite(v) for v in nums): return None
        if not index and (min(nums)<0 or not 99.5<=sum(nums)<=100.5): return None
        return nums
    matrix = {s:[values(s,p) for p in periods] for s in sources}
    missing = [all(matrix[s][i] is None for s in sources) for i in range(len(periods))]
    gaps = missing if shared_gaps is None else [p in shared_gaps for p in periods]
    vertical = len(periods)>6 or any(len(p)>7 for p in periods) or any(gaps)
    # A missing month uses a thin, labelled slot, never a zero-valued observation.
    regular = max(34 if vertical else 73,(440-21*sum(gaps))/max(1,gaps.count(False)))
    if index and len(sources)>1:
        regular=max(36 if len(periods)<=12 else 46,regular)
        height=max(height,32*len(sources)+18)
    cluster = bool(groups and len(sources)>1 and not index)
    if cluster:
        captions={s:textwrap.wrap(s,20) or [s] for s in sources}
        label_height=max(100 if any(missing) else 0,10+max(len(z) for parts in captions.values() for z in parts)*8)
        regular=max(len(sources)*max(43,15*max(map(len,captions.values()))+6)+14,regular)
    sizes = [21 if gap else regular for gap in gaps]
    x = 40
    centers = []
    for width in sizes:
        centers.append(x+width/2)
        x += width
    right = x
    w = round(right+12)
    levels = len(sources) if (not index or paired) and not cluster else 1
    h = height*levels + 26*(levels-1)
    top = 34 if cluster else 27 if levels>1 else 17
    bottom = top+h
    total = bottom+(label_height if cluster else 95 if vertical and any(len(p)>7 for p in periods) else 69 if vertical else 32)
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{total}" viewBox="0 0 {w} {total}" font-family="Arial" font-size="12" fill="#43556C">']
    def text(x,y,label,ink='#43556C',size=12,anchor='middle',rotate=False,bold=False):
        transform = f' transform="rotate(-90 {x:.2f} {y:.2f})"' if rotate else ''
        weight = ' font-weight="bold"' if bold else ''
        svg.append(f'<text x="{x:.2f}" y="{y:.2f}" text-anchor="{anchor}" font-size="{size}" fill="{ink}"{transform}{weight}>{escape(str(label))}</text>')
    def line(x1,y1,x2,y2,stroke='#E6ECF2',width=1):
        svg.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{stroke}" stroke-width="{width}"/>')
    def rect(x,y,width,height,fill):
        svg.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{width:.2f}" height="{height:.2f}" fill="{fill}"/>')
    def gap(x,y,extent):
        rect(x-9,y,18,extent,'#E1E6EC')
        text(x+4,y+extent/2,'Nav datu','#506077',11,rotate=True)
    for i,(p,x) in enumerate(zip(periods,centers)):
        if cluster:
            if missing[i]:
                text(x+4,bottom+7,p,size=11,anchor='end',rotate=True)
            else:
                rect(x-sizes[i]/2+5,2,sizes[i]-10,24,'#EDF2F7')
                text(x,19,p,BASELINE,13,bold=True)
        elif vertical: text(x+4,bottom+7,p,size=11,anchor='end',rotate=True)
        else: text(x,bottom+18,p,size=11)
    if index:
        nums = [v[0] for data in matrix.values() for v in data if v]
        if not nums: raise ValueError('Indeksam nav datu.')
        padding = max(2,(max(nums)-min(nums))*.16)
        lo,hi = bounds or (math.floor(min(nums)-padding),math.ceil(max(nums)+padding))
        def y(v): return top+h*(hi-v)/(hi-lo)
        for tick in sorted({_number(lo+(hi-lo)*i/5) for i in range(6)}):
            line(40,y(tick),right,y(tick))
            text(33,y(tick)+4,tick,anchor='end')
        for i,x in enumerate(centers):
            if missing[i]: gap(x,top,h)
        for s in sorted(sources,key=lambda s:s==ALL):
            reference = s==ALL and len(sources)>1
            prev=None
            for i,(x,v) in enumerate(zip(centers,matrix[s])):
                if not v:
                    prev=None
                    continue
                pos=y(v[0])
                if prev: line(*prev,x,pos,palette[s],2.2 if reference else 2.5)
                if reference:
                    svg.append(f'<rect x="{x-3.5:.2f}" y="{pos-3.5:.2f}" width="7" height="7" fill="{BASELINE}" stroke="white" stroke-width="1"/>')
                else:
                    svg.append(f'<circle cx="{x:.2f}" cy="{pos:.2f}" r="3.3" fill="{palette[s]}"/>')
                prev=(x,pos)
        for i,x in enumerate(centers):
            at_x=sorted((matrix[s][i][0],s) for s in sources if matrix[s][i])
            labels=[(v,s) for v,s in reversed(at_x) if data_label(v)]
            segments=[]
            for v,s in at_x:
                for j in (i-1,i+1):
                    if 0<=j<len(centers) and matrix[s][j]:
                        segments.append((y(v),y(v)+(y(matrix[s][j][0])-y(v))*16/abs(centers[j]-x)))
            slots=label_centers([y(v) for v,s in labels],[y(v) for v,s in at_x],segments,top,bottom)
            for (v,s),yy in zip(labels,slots):
                if abs(yy-y(v))>24:
                    side=1 if yy<y(v) else -1
                    svg.append(f'<path d="M{x+4},{y(v)} L{x+18},{y(v)} V{yy+side*7} H{x+14}" fill="none" stroke="{palette[s]}" stroke-width="0.9"/>')
            for (v,s),yy in zip(labels,slots):
                if any(min(a,b)-8<=yy<=max(a,b)+8 for a,b in segments):
                    span=8*len(data_label(v))+3
                    rect(x-span/2,yy-7,span,14,'#FFFFFF')
                text(x,yy+4,data_label(v),palette[s],13,bold=s==ALL)
    else:
        for j,s in enumerate(sources):
            start=top if cluster else top+j*(height+26)
            if not cluster and len(sources)>1: text(40,start-8,METHODS.get(s,s),anchor='start',bold=True)
            for tick in (range(0,101,25) if not cluster or not j else []):
                pos=start+height*(1-tick/100)
                line(40,pos,right,pos)
                text(33,pos+4,tick,anchor='end')
            visible=set([i for i,v in enumerate(matrix[s]) if v][::-1][::label_step])
            for i,(x,v) in enumerate(zip(centers,matrix[s])):
                width=sizes[i]-2
                if cluster:
                    if missing[i]:
                        if not j:gap(x,start,height)
                        continue
                    step=(sizes[i]-12)/len(sources)
                    x+=(j-(len(sources)-1)/2)*step
                    width=step-5
                    if s==ALL:
                        rect(x-width/2,bottom+3,width,label_height-4,'#EDF2F7')
                    for n,part in enumerate(captions[s]):
                        offset=(n-(len(captions[s])-1)/2)*15
                        text(x+4+offset,bottom+10,part,groups[s],12,
                             anchor='end',rotate=True,bold=True)
                if not v:
                    gap(x,start,height)
                    continue
                pos=start
                labels=[]
                for name,val in zip(answers,v):
                    extent=height*val/100
                    rect(x-width/2,pos,width,extent,palette[name])
                    if i in visible and val>0: labels.append((pos+extent/2,data_label(val)))
                    pos+=extent
                # Separate adjacent small labels without changing segment heights.
                cursor=start+8
                coords=[]
                for mid,_ in labels:
                    coords.append(max(cursor,mid))
                    cursor=coords[-1]+15
                cursor=start+height-8
                for k in reversed(range(len(labels))):
                    coords[k]=min(coords[k],cursor)
                    cursor=coords[k]-15
                for yy,(_,number) in zip(coords,labels):
                    text(x,yy+4,number,'#000000',13,bold=True)
                if cluster and s==ALL:
                    svg.append(f'<rect x="{x-width/2:.2f}" y="{start}" width="{width:.2f}" height="{height}" fill="none" stroke="{BASELINE}" stroke-width="1"/>')
    svg.append('</svg>')
    encoded=base64.b64encode(''.join(svg).encode()).decode()
    min_width=min(410,w) if groups and not cluster and len(periods)<=12 else w
    names = (['Indekss'] if len(sources)==1 else [METHODS.get(s,s) for s in sources]) if index else answers
    key = legend(series_names or names,palette.values())
    group_key='<div style="font:600 13px Arial;color:#43556C;padding-top:6px">Atbildes</div>' if cluster else ''
    return ('<div class="barometer-chart" dir="rtl" role="region" aria-label="Grafiks; ritiniet horizontāli, lai skatītu visus periodus" tabindex="0" '
            'style="width:100%;overflow-x:auto;min-width:0;scrollbar-color:#8896A6 #EDF0F4">'
            f'<img dir="ltr" alt="Rezultātu grafiks{escape(": "+", ".join(sources)) if groups else ""}" style="display:block;width:100%;min-width:{min_width}px;max-width:{max(640,w)}px;margin:0 auto;height:auto" '
            'src="data:image/svg+xml;base64,'+encoded+'"></div>'+group_key+key+
            '<div style="font:11px Arial;color:#637187;padding:6px 0">Datu avots: SKDS veiktas aptaujas</div>')


def saved_trend(item):
    """Render a misordered percentage series only from the recipient's frozen values."""
    if not item.get('trend') or item.get('index') or item.get('compare'):
        return None
    rows=item.get('data') or []
    names=list(dict.fromkeys(r['answer'] for r in rows))
    if names==ordered_answers(names):
        return None
    return trend_html(rows,colors=item.get('colors'),label_step=item.get('label_step',1))


def reorder_saved_trends(html,entries):
    """Replace the image and its own legend as one unit. Leave all other blocks alone."""
    charts=[e for e in entries if e.get('trend') or not e.get('index')]
    markers=list(re.finditer('<div class="barometer-chart"',html))
    if len(markers)!=len(charts):
        return html
    footer='Datu avots: SKDS veiktas aptaujas</div>'
    pieces=[]
    cursor=0
    for i,entry in enumerate(charts):
        start=markers[i].start()
        limit=markers[i+1].start() if i+1<len(charts) else len(html)
        end=html.find(footer,start,limit)
        if end<0 or html.find('class="trend-legend"',start,end)<0:
            continue
        replacement=saved_trend(entry)
        if replacement:
            pieces.extend([html[cursor:start],replacement])
            cursor=end+len(footer)
    return ''.join(pieces)+html[cursor:]
