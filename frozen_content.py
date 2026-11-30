"""Decode only aggregates explicitly frozen into the selected client copy."""
import base64
import json
import re
import zlib
MARKER=rb'<!--rh-groups-v1:([A-Za-z0-9+/=]+)-->'

def snapshot_exports(body):
    """Only frozen authorized report content; never load the current project."""
    match=re.search(rb'<!--rh-excel-v1:([A-Za-z0-9+/=]+)-->',body)
    if not match:return {'title':'Barometrs','items':[]}
    decoder=zlib.decompressobj();raw=decoder.decompress(base64.b64decode(match[1],validate=True),20_000_001)
    if len(raw)>20_000_000 or decoder.unconsumed_tail or not decoder.eof:raise ValueError('Nederīgi lejupielādes dati.')
    result=json.loads(raw)
    if result.get('version')!=1:raise ValueError('Neatbalstīta lejupielādes versija.')
    return result

def snapshot_groups(body):
    match=re.search(MARKER,body)
    if not match:return []
    decoder=zlib.decompressobj()
    raw=decoder.decompress(base64.b64decode(match[1],validate=True),20_000_001)
    if len(raw)>20_000_000 or decoder.unconsumed_tail or not decoder.eof:raise ValueError('Nederīgs klienta grupu saturs.')
    views=json.loads(raw)
    if not isinstance(views,list) or not 1<=len(views)<=20 or any(not isinstance(v.get('label'),str) or not isinstance(v.get('html'),str) for v in views):
        raise ValueError('Nederīgs klienta grupu saraksts.')
    return views

def group_body(body,position):
    views=snapshot_groups(body)
    if not views:
        if position!=0:raise ValueError('Nepieejama grupa.')
        return body
    if type(position)!=int or not 0<=position<len(views):raise ValueError('Nepieejama grupa.')
    return views[position]['html'].encode('utf-8')
