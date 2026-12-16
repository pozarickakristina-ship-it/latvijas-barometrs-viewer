"""Only equivalent codes in the corresponding Barometer dimensions are merged."""
from functools import lru_cache

CITIZEN='Pilsonība'
SECTOR='Nodarbinātības sektors'
ALIASES={
    CITIZEN:{
        'jā':'LR pilsoņi','lr pilsonis':'LR pilsoņi','lr pilsoņi':'LR pilsoņi',
        'nē':'Respondenti bez LR pilsonības','respondenti bez lr pilsonības':'Respondenti bez LR pilsonības',
    },
    SECTOR:{
        'nestrādāju':'Nestrādā','nestrādā':'Nestrādā',
        'cits':'Cits','cits (gadījuma darbi, strādāju apmaksātu darbu sab. org.)':'Cits',
        'publiskajā sektorā (valsts, pašvaldības)':'Publiskajā sektorā',
        'nezin/na':'Nezinu','nezinu':'Nezinu',
    },
}


@lru_cache(maxsize=256)
def canonical(name,value):
    if name not in ALIASES or value is None:return value
    key=' '.join(value.split()).casefold()
    return ALIASES[name].get(key,value)


def normalize_saved(data):
    """Update a freshly decoded interactive slice only; no new fields or records."""
    changed=[]
    for i,(name,values) in enumerate(data['dimensions'].items()):
        if name not in ALIASES:continue
        clean=list(dict.fromkeys(canonical(name,v) for v in values))
        if clean!=values:
            data['dimensions'][name]=clean
            changed.append((i,name))
    if not changed:return data
    for wave in data['waves']:
        for keys,_ in wave['cells']:
            for i,name in changed:
                keys[i]=canonical(name,keys[i])
    start=data.get('start',{})
    for groups in [start.get('filters',[])]+list(start.get('overrides',{}).values()):
        unique=[]
        for f in groups:
            for _,name in changed:
                if name in f:f[name]=list(dict.fromkeys(canonical(name,v) for v in f[name]))
            if f not in unique:unique.append(f)
        groups[:]=unique
    return data
