"""Three independent local poster variants, with a persistent explicit choice.

The existing cover_path/cover_mode columns remain a compatibility projection for
catalog jobs. Variant ownership lives in small child tables, not in search code.
"""
import hashlib
from pathlib import Path

KINDS = ('official','generated','custom')
PRIORITY = ('custom','official','generated')


def initialize(connection, backup=None):
    if connection.execute("SELECT 1 FROM sqlite_master WHERE name='item_posters'").fetchone():
        return
    if backup: backup()
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name='item_posters'").fetchone():return
        connection.execute("CREATE TABLE item_posters (item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE, kind TEXT NOT NULL CHECK(kind IN ('official','generated','custom')), path TEXT NOT NULL, PRIMARY KEY(item_id,kind))")
        connection.execute("CREATE TABLE poster_choices (item_id INTEGER PRIMARY KEY REFERENCES library_items(id) ON DELETE CASCADE, kind TEXT NOT NULL CHECK(kind IN ('official','generated','custom','none')), explicit INTEGER NOT NULL CHECK(explicit IN (0,1)))")
        for row in connection.execute('SELECT id,cover_path,cover_mode FROM library_items').fetchall():
            kind=legacy_kind(row['cover_path'],row['cover_mode'])
            if row['cover_path']:
                connection.execute('INSERT INTO item_posters VALUES (?,?,?)',(row['id'],kind,row['cover_path']))
            if row['cover_path'] or row['cover_mode']=='none':
                connection.execute('INSERT INTO poster_choices VALUES (?,?,?)',(row['id'],'none' if row['cover_mode']=='none' else kind,int(row['cover_mode'] in ('user','none'))))


def legacy_kind(path,mode):
    name=Path(path or '').name
    return 'custom' if '/custom/' in str(path).replace('\\','/') or mode=='user' and name.startswith('fl-') else 'official'


def state(connection,item_id):
    paths={row['kind']:row['path'] for row in connection.execute('SELECT kind,path FROM item_posters WHERE item_id=?',(item_id,))}
    choice=connection.execute('SELECT kind,explicit FROM poster_choices WHERE item_id=?',(item_id,)).fetchone()
    return {'paths':paths,'kind':choice['kind'] if choice else 'none','explicit':bool(choice and choice['explicit'])}


def states(connection,ids):
    import json
    values=json.dumps(ids);result={i:{'paths':{},'kind':'none','explicit':False} for i in ids}
    for row in connection.execute('SELECT * FROM item_posters WHERE item_id IN (SELECT value FROM json_each(?))',(values,)):
        result[row['item_id']]['paths'][row['kind']]=row['path']
    for row in connection.execute('SELECT * FROM poster_choices WHERE item_id IN (SELECT value FROM json_each(?))',(values,)):
        result[row['item_id']].update(kind=row['kind'],explicit=bool(row['explicit']))
    return result


def project(connection,item_id,preference='official'):
    s=state(connection,item_id)
    if not s['explicit']:
        order=('custom',preference,'generated' if preference=='official' else 'official')
        s['kind']=next((k for k in order if s['paths'].get(k)),'none')
        connection.execute('INSERT OR REPLACE INTO poster_choices VALUES (?,?,0)',(item_id,s['kind']))
    path=s['paths'].get(s['kind'])
    return {'cover_path':path,'cover_mode':'none' if s['kind']=='none' and s['explicit'] else 'user' if s['explicit'] else 'auto'}


def record(connection,item,patch,preference='official'):
    """Capture a legacy cover write inside its original transaction."""
    if 'cover_path' not in patch: return patch
    patch=dict(patch);path=patch['cover_path'];mode=patch.get('cover_mode',item.get('cover_mode','auto'))
    if path:
        kind=legacy_kind(path,mode)
        connection.execute('INSERT OR REPLACE INTO item_posters VALUES (?,?,?)',(item['id'],kind,path))
        if kind=='custom':
            connection.execute("INSERT OR REPLACE INTO poster_choices VALUES (?,'custom',1)",(item['id'],))
        elif mode=='user' and not state(connection,item['id'])['explicit']:
            connection.execute("INSERT OR REPLACE INTO poster_choices VALUES (?,'official',1)",(item['id'],))
    elif mode=='none':
        connection.execute("INSERT OR REPLACE INTO poster_choices VALUES (?,'none',1)",(item['id'],))
    patch.update(project(connection,item['id'],preference))
    return patch


class PosterService:
    def __init__(self,store,covers,configuration):
        self.store,self.covers,self.configuration=store,covers,configuration
        self.directory=covers.directory.parent/'posters'

    def preference(self): return self.configuration.get()['cover_preference']

    def states(self,ids):
        with self.store._connection() as connection: return states(connection,ids)

    def resolve(self, item, s, *, available=None):
        if available is None:
            available = self.covers.available
        s=s or {'paths':{},'kind':'none','explicit':False}
        paths=s['paths']
        # Only old queue DTOs without an item identity use the legacy reference.
        if not paths and item.get('cover_path'):
            kind=legacy_kind(item['cover_path'],item.get('cover_mode'))
            s={**s,'paths':{kind:item['cover_path']},'kind':kind,'explicit':item.get('cover_mode') in ('user','none')}
            paths=s['paths']
        selected=s['kind']
        if item.get('cover_mode')=='none' and s['explicit']: selected='none'
        display=next((k for k in dict.fromkeys((selected,*PRIORITY)) if k in KINDS and available(paths.get(k))),'none') if selected!='none' or not s['explicit'] else 'none'
        return {**{k+'_cover_path':paths.get(k) for k in KINDS},'active_cover_type':selected,'cover_choice_explicit':s['explicit'],'display_cover_type':display,'cover_path':paths.get(display)}

    def save(self,item_id,kind,path,*,choose=False,replace=True,expected=None):
        from .storage import now,ValidationError
        if kind not in KINDS: raise ValidationError('Choose a supported cover type.')
        if not self.covers.available(path): raise ValidationError('This cover file is unavailable.')
        with self.store._connection(write=True) as c:
            current=self.store._get(c,item_id);old=state(c,item_id)['paths'].get(kind)
            if expected and any(current[k]!=expected[k] for k in ('title','original_title','release_year','category','source_provider','source_id')):raise ValidationError('The work changed. Review the poster again.')
            if old and old!=path and not replace and self.covers.available(old): return False
            c.execute('INSERT OR REPLACE INTO item_posters VALUES (?,?,?)',(item_id,kind,path))
            if choose:c.execute('INSERT OR REPLACE INTO poster_choices VALUES (?,?,1)',(item_id,kind))
            patch=project(c,item_id,self.preference())
            c.execute('UPDATE library_items SET cover_path=?,cover_mode=?,updated_at=? WHERE id=?',(patch['cover_path'],patch['cover_mode'],now(),item_id))
        return True

    def choose(self,item_id,kind):
        from .storage import ValidationError,now
        if kind not in (*KINDS,'none'):raise ValidationError('Choose an available cover type.')
        with self.store._connection(write=True) as c:
            self.store._get(c,item_id);s=state(c,item_id)
            if kind!='none' and not self.covers.available(s['paths'].get(kind)):raise ValidationError('This cover is unavailable. Choose another variant.')
            c.execute('INSERT OR REPLACE INTO poster_choices VALUES (?,?,1)',(item_id,kind))
            patch=project(c,item_id)
            c.execute('UPDATE library_items SET cover_path=?,cover_mode=?,updated_at=? WHERE id=?',(patch['cover_path'],patch['cover_mode'],now(),item_id))
        return self.store.get_item(item_id)

    def remove_custom(self,item_id):
        from .storage import now
        with self.store._connection(write=True) as c:
            self.store._get(c,item_id);s=state(c,item_id)
            c.execute("DELETE FROM item_posters WHERE item_id=? AND kind='custom'",(item_id,))
            if s['kind']=='custom':c.execute("INSERT OR REPLACE INTO poster_choices VALUES (?,'none',0)",(item_id,))
            patch=project(c,item_id,self.preference())
            c.execute('UPDATE library_items SET cover_path=?,cover_mode=?,updated_at=? WHERE id=?',(patch['cover_path'],patch['cover_mode'],now(),item_id))
        # Old and shared files are retained conservatively.
        return self.store.get_item(item_id)

    def update_preference(self):
        from .storage import now
        preference=self.preference()
        with self.store._connection(write=True) as c:
            for row in c.execute('SELECT item_id FROM poster_choices WHERE explicit=0').fetchall():
                p=project(c,row['item_id'],preference)
                c.execute('UPDATE library_items SET cover_path=?,cover_mode=?,updated_at=? WHERE id=? AND (cover_path IS NOT ? OR cover_mode!=?)',(p['cover_path'],p['cover_mode'],now(),row['item_id'],p['cover_path'],p['cover_mode']))
