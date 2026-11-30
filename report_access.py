"""Read frozen copies only. No editor, project listing or account login."""
import hashlib
import hmac
import re
import time
from contextlib import contextmanager
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

class AccessDenied(Exception):
    pass

class ReportStore:
    test_sqlite = False
    def __init__(self, dsn):
        self.pool = ConnectionPool(dsn, min_size=0, max_size=4, timeout=10,
            kwargs={"row_factory":dict_row, "connect_timeout":10,
                    "prepare_threshold":None,
                    "options":"-c statement_timeout=15000 -c lock_timeout=5000"})
    @contextmanager
    def transaction(self):
        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute("SET LOCAL search_path=research_hub,pg_catalog")
                yield conn
    @staticmethod
    def sql(conn, query, args=()):
        return conn.execute(query, args)

class AccessCodeRequired(AccessDenied):
    """No report metadata or body may be sent before the code is verified."""

def code_digest(code,salt):
    normalized=re.sub(r'[\s-]','',str(code)).upper()
    return hashlib.pbkdf2_hmac('sha256',normalized.encode(),bytes.fromhex(salt),600_000).hex()

def read_share(store,token,cache=None,*,access_code=None,require_code=True):
    if not isinstance(token,str) or not re.fullmatch(r'(?:[A-Za-z0-9_-]{22}|[A-Za-z0-9_-]{43})',token):
        raise AccessDenied('Saite nav derīga vai tās piekļuve ir atsaukta.')
    digest=hashlib.sha256(token.encode()).hexdigest()
    denied=None
    with store.transaction() as conn:
        # Never cache authorization. Tokens are not project membership or login.
        head=store.sql(conn,'''SELECT id,title,digest FROM rh_report_shares
            WHERE token_hash=%s AND revoked_at IS NULL''',(digest,)).fetchone()
        if not head:raise AccessDenied('Saite nav derīga vai tās piekļuve ir atsaukta.')
        suffix='' if store.test_sqlite else ' FOR UPDATE'
        protection=store.sql(conn,'SELECT * FROM rh_report_codes WHERE share_id=%s'+suffix,(head['id'],)).fetchone()
        if not protection:
            raise AccessDenied('Šai kopijai vēl nav piekļuves koda. Lūdziet pārskata autoram to izveidot.')
        if protection:
            if not access_code:raise AccessCodeRequired('Ievadiet atsevišķi saņemto piekļuves kodu.')
            stamp=time.time();window=protection['window_start'];failures=protection['failures']
            if stamp-window>=60:window=stamp;failures=0
            if failures>=5:
                denied='Pārāk daudz mēģinājumu. Mēģiniet vēlreiz pēc vienas minūtes.'
            elif len(str(access_code))>100 or not hmac.compare_digest(code_digest(access_code,protection['salt']),protection['code_hash']):
                store.sql(conn,'UPDATE rh_report_codes SET failures=%s,window_start=%s WHERE share_id=%s',
                          (failures+1,window,head['id']))
                denied='Piekļuves kods nav pareizs.'
        # Commit failed attempts before raising; a new browser/session cannot reset them.
        if denied:result=None
        else:
            key=(head['id'],head['digest'])
            if cache is not None and key in cache:return cache[key]
            row=store.sql(conn,'SELECT body FROM rh_report_shares WHERE token_hash=%s AND revoked_at IS NULL',(digest,)).fetchone()
            if not row:raise AccessDenied('Saite nav derīga vai tās piekļuve ir atsaukta.')
            result=dict(head,body=bytes(row['body']))
            if hashlib.sha256(result['body']).hexdigest()!=head['digest']:raise ValueError('Neizdevās pārbaudīt pārskata integritāti.')
            if cache is not None:cache.clear();cache[key]=result
    if denied:raise AccessDenied(denied)
    return result
