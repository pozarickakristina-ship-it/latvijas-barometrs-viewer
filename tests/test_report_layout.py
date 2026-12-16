import base64
from io import BytesIO
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from report_layout import report_html
from report_exports import workbook
from trend_display import months, trend_html


def charts(sources=('WEB',)):
    dates = ('07.2026', '09.2026', '10.2026')
    return [dict(title=name, index=index, trend=True, label_step=2,
                 data=[dict(period=p, source=s, answer=a, value=v)
                       for s in sources for p in dates for a,v in values])
            for name,index,values in [('Atbildes',False,[('Pareizā',60),('Nepareizā',40)]),
                                      ('Indekss',True,[('Indekss',20)])]]


def test_frozen_pair_keeps_key_outside_scroll_and_metrics_below():
    img = '<div class="barometer-chart"><img src="old"></div>'
    old = ('<section id="barometer_n1"><div class="chart-grid"><div><h3>Atbilžu dinamika · %</h3>'
           +img+'</div><div><h3>Nosaukums</h3><div class="muted">10.2026</div>'
           '<div class="value">20</div><p style="color:#008800">▲ +1</p>'+img+'</div></div></section>')
    html = report_html(old,charts())
    assert html.count('></div><div class="trend-legend"') == 2
    assert 'Interneta aptauja' not in html and 'Indeksa dinamika' in html
    assert html.index('▲ +1') > html.rindex('base64,')
    a,b = [ET.fromstring(base64.b64decode(blob)) for blob in re.findall('base64,([^"]+)',html)]
    assert a.get('viewBox') == b.get('viewBox')
    assert list(a.itertext()).count('Nav datu') == 1
    assert list(a.itertext()).count('60') == 2
    assert len(b.findall('{*}circle')) == 3
    assert len([line for line in b.findall('{*}line') if line.get('stroke-width')=='2.5']) == 1
    assert report_html(html,charts()) == html


def test_both_methods_export_independent_stacks_and_one_joint_index():
    items = charts(('WEB','PAPI'))
    items[0]['colors'] = {'Pareizā':'#112233'}
    assert '#112233' in trend_html(items[0]['data'], colors=items[0]['colors'])
    with ZipFile(BytesIO(workbook(items))) as z:
        plots = [z.read(p).decode() for p in sorted(z.namelist()) if p.startswith('xl/charts/chart')]
        assert len(plots) == 3
        assert all('<c:legend>' in xml and 'dati!' in xml for xml in plots)
        assert all('112233' in xml and 'D98494' in xml for xml in plots[:2])
        assert 'Interneta aptauja' in plots[0] and 'Tiešās intervijas' in plots[1]
        assert plots[2].count('<c:ser>') == 2


def test_combined_wave_does_not_create_false_gap():
    periods = ['03.2025','04–05.2025','07.2025']
    assert months([{'period':p} for p in periods]) == periods[:2]+['06.2025','07.2025']


def test_saved_trend_reorders_the_scale_without_shuffling_values():
    from report_exports import matrix
    from trend_display import answer_color
    answers=['Grūti pateikt','Nebūs mainījies','Nedaudz uzlabojies','Ievērojami uzlabojies',
             'Drīzāk pasliktinājies','Ievērojami pasliktinājies']
    rows=[dict(period='04.2025',source='WEB',answer=a,value=v)
          for a,v in zip(answers,[5,35,20,10,23,7])]
    entry=dict(data=rows,trend=True,index=False)
    old=('<div class="barometer-chart"><img src="old"></div><div class="trend-legend">old</div>'
         '<div>Datu avots: SKDS veiktas aptaujas</div><p>After</p>')
    html=report_html(old,[entry])
    assert html.endswith('<p>After</p>') and html.count('trend-legend')==1
    order=[answers[i] for i in [3,2,1,0,4,5]]
    assert sorted(order,key=html.index)==order
    svg=ET.fromstring(base64.b64decode(re.search('base64,([^"]+)',html)[1]))
    assert [t.text for t in svg.findall('{*}text') if t.get('fill')=='#000000']==['10','20','35','5','23','7']
    assert [t.get('fill') for t in svg.findall('{*}rect')]==[answer_color(a) for a in order]
    assert matrix(entry)[1:3]==(order,[[10,20,35,5,23,7]])
    assert report_html(html,[entry])==html
