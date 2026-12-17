import base64
from contextlib import contextmanager
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import sys
import zipfile
import zlib
import xml.etree.ElementTree as ET
import pytest
sys.path.insert(0,str(Path(__file__).parents[1]))
from report_access import AccessDenied,code_digest,read_share
from frozen_content import snapshot_groups,group_body
from report_exports import frozen_excel

TOKEN='a'*22
CODE='ABCD-EFGH-JKLM'
BODY=b'<!DOCTYPE html><p>Private synthetic report</p>'
class Store:
    test_sqlite=True
    def __init__(self):
        self.conn=sqlite3.connect(':memory:',check_same_thread=False);self.conn.row_factory=sqlite3.Row
        self.conn.executescript('CREATE TABLE rh_report_shares(id TEXT,title TEXT,digest TEXT,token_hash TEXT,revoked_at TEXT,body BLOB); CREATE TABLE rh_report_codes(share_id TEXT,salt TEXT,code_hash TEXT,failures INTEGER,window_start REAL);')
        self.conn.execute('INSERT INTO rh_report_shares VALUES(?,?,?,?,?,?)',('id','Private title',hashlib.sha256(BODY).hexdigest(),hashlib.sha256(TOKEN.encode()).hexdigest(),None,BODY))
        self.conn.execute('INSERT INTO rh_report_codes VALUES(?,?,?,?,?)',('id','ab'*16,code_digest(CODE,'ab'*16),0,0));self.conn.commit()
    @contextmanager
    def transaction(self):
        with self.conn:yield self.conn
    def sql(self,c,q,p=()):return c.execute(q.replace('%s','?'),p)

@pytest.fixture
def store():return Store()

def test_gate_rotation_revocation_and_cache(store):
    cache={}
    for code in [None,'wrong']:
        with pytest.raises(AccessDenied):read_share(store,TOKEN,cache,access_code=code)
        assert not cache
    assert read_share(store,TOKEN,cache,access_code=CODE.lower().replace('-',' '))['body']==BODY
    store.conn.execute('UPDATE rh_report_codes SET code_hash=?',(code_digest('NEW-CODE','ab'*16),));store.conn.commit()
    with pytest.raises(AccessDenied):read_share(store,TOKEN,cache,access_code=CODE)
    assert read_share(store,TOKEN,cache,access_code='NEW-CODE')['body']==BODY
    store.conn.execute("UPDATE rh_report_shares SET revoked_at='now'");store.conn.commit()
    with pytest.raises(AccessDenied):read_share(store,TOKEN,cache,access_code='NEW-CODE')

def test_legacy_always_fails_closed(store):
    store.conn.execute('DELETE FROM rh_report_codes');store.conn.commit()
    with pytest.raises(AccessDenied):read_share(store,TOKEN,access_code=CODE,require_code=False)

def test_attempts_persist_and_expire(store,monkeypatch):
    import report_access
    monkeypatch.setattr(report_access.time,'time',lambda:1000)
    for _ in range(5):
        with pytest.raises(AccessDenied):read_share(store,TOKEN,{},access_code='wrong')
    assert store.conn.execute('SELECT failures FROM rh_report_codes').fetchone()[0]==5
    with pytest.raises(AccessDenied,match='Pārāk'):read_share(store,TOKEN,{},access_code=CODE)
    monkeypatch.setattr(report_access.time,'time',lambda:1061)
    assert read_share(store,TOKEN,{},access_code=CODE)['body']==BODY

def test_wrong_token_and_integrity(store):
    for token in ['short','b'*22]:
        with pytest.raises(AccessDenied):read_share(store,token,access_code=CODE)
    store.conn.execute("UPDATE rh_report_shares SET body=?",(b'corrupt',));store.conn.commit()
    with pytest.raises(ValueError,match='integrit'):read_share(store,TOKEN,access_code=CODE)

def manifest(items):
    raw=json.dumps({'version':1,'title':'Synthetic report','items':items}).encode()
    return b'<!DOCTYPE html><!--rh-excel-v1:'+base64.b64encode(zlib.compress(raw))+b'-->'

def test_xlsx_native_charts_data_only_on_dati():
    items=[dict(title='Index',index=True,trend=True,label_step=2,data=[dict(question='Q',answer='Index',source='WEB',period=p,value=v) for p,v in [('01.2025',-10),('03.2025',-4),('04.2025',0)]]),
           dict(title='Distribution',donut=True,data=[dict(question='Q',answer=a,source='WEB',period='04.2025',value=v) for a,v in [('Pozitīvi',60),('Negatīvi',40)]])]
    result=frozen_excel(manifest(items))
    from openpyxl import load_workbook
    wb=load_workbook(BytesIO(result))
    assert wb.sheetnames==['Grafiks 01','Grafiks 02','dati']
    assert sum(len(s._charts) for s in wb)==2
    for ws in list(wb)[:2]:
        assert [c.value for row in ws for c in row if c.value is not None]==['Datu avots: SKDS veiktas aptaujas']
    assert wb['dati']['A6'].value=='02.2025' and wb['dati']['B6'].value is None
    with zipfile.ZipFile(BytesIO(result)) as z:
        assert z.testzip() is None
        for path in z.namelist():
            if path.endswith(('.xml','.rels')):ET.fromstring(z.read(path))
        chart=z.read('xl/charts/chart1.xml').decode()
        assert 'dati!' in chart and '<c:dispBlanksAs val="zero"' not in chart and '<c:dispBlanksAs val="span"' not in chart
        assert '<c:showVal val="1"' in chart
        assert '<c:delete val="1"' in chart
    with pytest.raises(ValueError):frozen_excel(manifest(items),[20])
    assert len(load_workbook(BytesIO(frozen_excel(manifest(items),[1]))).sheetnames)==2

def test_group_boundary():
    views=[{'label':'Group A','html':'<!DOCTYPE html>A'},{'label':'Group B','html':'<!DOCTYPE html>B'}]
    body=b'<!DOCTYPE html><!--rh-groups-v1:'+base64.b64encode(zlib.compress(json.dumps(views).encode()))+b'-->'
    assert len(snapshot_groups(body))==2
    assert group_body(body,1)==b'<!DOCTYPE html>B'
    with pytest.raises(ValueError):group_body(body,2)

def test_ui_gate_and_no_editor(store,monkeypatch):
    from streamlit.testing.v1 import AppTest
    import report_access
    monkeypatch.setattr(report_access,'ReportStore',lambda _:store)
    app=Path(__file__).parents[1]/'app.py'
    at=AppTest.from_file(str(app),default_timeout=30)
    at.secrets['reports']={'database_url':'test'}
    at.query_params.update(r=TOKEN,edit='true',project='arbitrary')
    at.run()
    assert not at.exception and not at.get('html') and not at.get('download_button')
    assert not at.get('file_uploader')
    at.text_input[0].set_value('wrong');at.button[0].click().run()
    assert at.error and not at.get('html')
    at.text_input[0].set_value(CODE);at.button[0].click().run()
    assert not at.exception and any('Private synthetic report' in h.value for h in at.get('html'))
    store.conn.execute("UPDATE rh_report_shares SET revoked_at='now'");store.conn.commit()
    at.run()
    assert at.error and not at.get('html')

def test_root_lists_nothing():
    from streamlit.testing.v1 import AppTest
    at=AppTest.from_file(str(Path(__file__).parents[1]/'app.py')).run()
    assert not at.exception and not at.get('html') and not at.get('download_button') and not at.get('file_uploader')


def test_interactive_report_gate_and_restricted_fields(store, monkeypatch):
    from streamlit.testing.v1 import AppTest
    from group_explorer import MARK
    import report_access
    monkeypatch.setattr(report_access, 'ReportStore', lambda _:store)
    data = dict(dimensions={'Grupa':['Pirmā','Otrā']},
                metrics={'q':dict(name='Vērtējums',question='Test',answers=['Jā','Nē'],members=[],index=False)},
                waves=[dict(source='WEB',period=p,weighted=False,cells=[
                    [['Pirmā'],{'q':[40,40,0,0,0,20,20]}],
                    [['Otrā'],{'q':[10,10,0,0,0,7,3]}]]) for p in ['01.2025','02.2025']])
    raw = json.dumps(data).encode()
    body = BODY + MARK + base64.b64encode(zlib.compress(raw)) + b'-->'
    store.conn.execute('UPDATE rh_report_shares SET digest=?,body=?',(hashlib.sha256(body).hexdigest(),body))
    store.conn.commit()
    at = AppTest.from_file(str(Path(__file__).parents[1]/'app.py'),default_timeout=30)
    at.secrets['reports']={'database_url':'interactive-test'}
    at.query_params.update(r=TOKEN)
    at.run()
    assert not at.radio and not at.get('html')
    at.text_input[0].set_value(CODE)
    at.button[0].click().run()
    assert not at.exception and not at.error
    assert all('rh-cuts' not in h.value for h in at.get('html'))
    at.radio[0].set_value('Grupu analīze').run()
    at.multiselect(key='report_id_cut_groups').set_value(['Grupa: Pirmā','Grupa: Otrā']).run()
    at.selectbox(key='report_id_view_q').select('Izvēlētās atbildes dinamika').run()
    assert not at.error and not at.exception and at.get('download_button')
    assert all('Indekss' not in r.options for r in [*at.radio,*at.selectbox])
    html = ''.join(h.value for h in at.get('html'))
    assert set(at.dataframe[0].value['%'])=={'50','—'} and 'rh-cuts' not in html
    store.conn.execute("UPDATE rh_report_shares SET revoked_at='now'")
    store.conn.commit()
    at.run()
    assert at.error and not at.get('html') and not at.get('download_button')
