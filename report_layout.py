"""Upgrade presentation of legacy HTML only from its own frozen, selected series."""
import base64
import re
from trend_display import PASTEL, color, legend, trend_html, reorder_saved_trends

CHART = re.compile(r'<div class="barometer-chart"[^>]*><img [^>]+></div>')
GRID = re.compile(r'<div class="chart-grid"><div><h3>Atbilžu dinamika · %</h3>(.*?)</div><div><h3>[^<]*</h3>(.*?)</div></div></section>',re.S)
KPI = re.compile(r'<div class="muted">([^<]+)</div><div class="value">([^<]+)</div><p style="color:(#[0-9A-Fa-f]{6})">([^<]+)</p>')


def _pair(match):
    left,right=match.groups()
    if not KPI.match(right): return match[0]
    badges=[]
    def badge(m):
        badges.append('<div style="font:14px Arial;display:flex;align-items:center;gap:6px 12px;flex-wrap:wrap">'
                      f'<span style="color:#536279">{m[1]}</span><strong style="font-size:21px">{m[2]}</strong>'
                      f'<span style="color:{m[3]}">{m[4]}</span></div>')
        return ''
    right=KPI.sub(badge,right)
    return ('<div class="chart-grid"><div><h3>Atbilžu dinamika · %</h3>'+left+
            '</div><div><h3>Indeksa dinamika</h3>'+right+''.join(badges)+'</div></div></section>')


def _distribution(original,item):
    # Preserve the frozen pie callouts and any explicit colour choices.
    match=re.search(r'base64,([A-Za-z0-9+/=]+)',original)
    if not match: return original
    svg=base64.b64decode(match[1],validate=True)
    custom=item.get('colors') or {}
    for old,new in PASTEL.items():
        if old not in custom.values():
            svg=svg.replace(b'fill="'+old.encode()+b'"',b'fill="'+new.encode()+b'"')
    names=list(dict.fromkeys(r['answer'] for r in item['data']))
    return original[:match.start(1)]+base64.b64encode(svg).decode()+original[match.end(1):]+legend(names,[color(a,custom) for a in names])


def report_html(html,items):
    if not items:return html
    if 'class="chart-grid trends"' in html or 'class="trend-legend"' in html:
        return reorder_saved_trends(html,items)
    # Old single-wave snapshots include table-only index entries, without an image.
    charts=[e for e in items if e.get('trend') or not e.get('index')]
    if len(CHART.findall(html))!=len(charts): return html
    html=re.sub(r'<section id="barometer_n[1-8]">.*?</section>',
                lambda section: GRID.sub(_pair,section[0]),html,flags=re.S)
    html=re.sub(r'<p class="muted">Skaitļi pie katras [^<]*</p>','',html)
    sequence=iter(enumerate(charts))
    def render(m):
        i,item=next(sequence)
        try:
            if not item.get('trend'): return _distribution(m[0],item)
            paired=bool(i and charts[i-1].get('trend') and not charts[i-1].get('index'))
            return trend_html(item['data'],index=item.get('index',False),colors=item.get('colors'),
                              label_step=item.get('label_step',1),paired=paired)
        except (ValueError,TypeError,KeyError,IndexError,OverflowError):
            return m[0]
    return CHART.sub(render,html)
