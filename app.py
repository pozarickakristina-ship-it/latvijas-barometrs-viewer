"""Standalone client page. No editor or project storage modules are imported."""
import re
import time
import streamlit as st
from report_access import AccessDenied, ReportStore, read_share
from frozen_content import snapshot_exports, snapshot_groups, group_body
from report_exports import frozen_excel
from report_layout import report_html

st.set_page_config(page_title='Latvijas barometrs · pārskati', page_icon='📊', layout='wide', initial_sidebar_state='collapsed')
MIME='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

@st.cache_resource
def get_store(dsn):
    return ReportStore(dsn)

def clear_grant():
    st.session_state.pop('_grant',None)
    st.session_state.pop('_report_cache',None)

def main():
    token=st.query_params.get('r') or st.query_params.get('share')
    if not token:
        st.title('Latvijas barometrs')
        st.info('Atveriet Jums nosūtīto pārskata saiti un ievadiet atsevišķi saņemto piekļuves kodu.')
        return
    grant=st.session_state.get('_grant',{})
    if grant.get('token')!=token or grant.get('until',0)<=time.time():
        clear_grant();grant={}
    supplied=grant.get('code')
    if not supplied:
        st.title('Atvērt pārskatu')
        st.write('Ievadiet piekļuves kodu, ko saņēmāt no pārskata autora.')
        with st.form('code',clear_on_submit=True):
            supplied=st.text_input('Piekļuves kods',type='password',max_chars=100)
            submitted=st.form_submit_button('Atvērt pārskatu',type='primary')
        if not submitted:return
    try:
        dsn=st.secrets.get('reports',{}).get('database_url')
        if not dsn:
            st.error('Klienta pārskats pašlaik nav pieejams.');return
        store=get_store(dsn)
        cache=st.session_state.setdefault('_report_cache',{})
        def authorized():
            if grant and grant['until']<=time.time():
                raise AccessDenied('Sesija beigusies. Ievadiet piekļuves kodu vēlreiz.')
            return read_share(store,token,cache,access_code=supplied)
        row=authorized()
        if not grant:
            st.session_state['_grant']={'token':token,'code':supplied,'until':time.time()+8*3600}
            st.rerun()
        if st.button('Aizvērt pārskatu'):
            clear_grant();st.rerun()
        from group_explorer import client_view
        filtered=client_view(row['body'],'report_'+row['id']+'_',authorized,original_excel=frozen_excel)
        if filtered is None:return
        views=snapshot_groups(filtered)
        position=0
        if len(views)>1:
            position=st.selectbox('Respondentu grupa',range(len(views)),format_func=lambda i:views[i]['label'])
        body=group_body(filtered,position)
        entries=snapshot_exports(body)['items']
        if entries:
            def download(positions=None):
                # Recheck code, expiry and revocation even for cached report bodies.
                return frozen_excel(group_body(authorized()['body'],position),positions)
            st.download_button('Lejupielādēt visus grafikus · Excel',data=lambda:download(),
                               file_name='latvijas-barometrs.xlsx',mime=MIME,on_click='ignore')
            with st.expander('Lejupielādēt atsevišķu grafiku'):
                selected=st.selectbox('Grafiks',range(len(entries)),format_func=lambda i:entries[i]['title'])
                st.download_button('Lejupielādēt grafiku · Excel',data=lambda:download([selected]),
                                   file_name='barometrs-grafiks.xlsx',mime=MIME,on_click='ignore')
                from barometer_png import frozen_chart,png_menu
                png_menu(st,frozen_chart(body,entries,selected),'report_'+row['id'],authorized)
        # Keep manifests on the server; only the chosen frozen view is rendered.
        html=re.sub(r'<!--rh-(?:excel|groups)-v1:[A-Za-z0-9+/=]+-->','',body.decode('utf-8'))
        st.html(report_html(html,entries))
    except (AccessDenied,ValueError) as exc:
        clear_grant();st.error(str(exc))
        if st.button('Ievadīt kodu vēlreiz'):st.rerun()
    except Exception:
        clear_grant()
        st.error('Neizdevās atvērt pārskatu. Mēģiniet vēlreiz vēlāk vai sazinieties ar pārskata autoru.')

main()
