"""Bounded, preview-first local generated-poster folder imports. No network."""
import hashlib
import json
import re
import stat
import threading
import time
from pathlib import Path, PurePosixPath
from uuid import uuid4

from .covers import MAX_BYTES, SUFFIXES, image_info
from .storage import RecordNotFound, ValidationError, normalize_title
from . import posters, history, game_sources

MAX_FILES=20_000
MAX_TOTAL=256*1024*1024
MAX_MANIFEST=4*1024*1024


def title_key(value):
    return ' '.join(re.sub(r'[^\w]+',' ',normalize_title(value)).split())


def linked(path):
    try:
        return path.is_symlink() or bool(getattr(path.lstat(),'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024))
    except FileNotFoundError:return False


def safe_file(folder,value):
    if not isinstance(value,str) or '\\' in value or ':' in value:
        raise ValidationError('A poster entry has an unsafe filename.')
    relative=PurePosixPath(value)
    if relative.is_absolute() or not relative.parts or any(p in ('.','..') or p.startswith('.') for p in relative.parts):
        raise ValidationError('A poster entry has an unsafe filename.')
    path=folder.joinpath(*relative.parts)
    for p in (path,*path.parents):
        if linked(p):raise ValidationError('Linked poster files or folders are not supported.')
        if p==folder:break
    if not path.resolve().is_relative_to(folder.resolve()):raise ValidationError('The poster must stay inside the selected folder.')
    return path


def filename_metadata(path,scope=None):
    stem=path.stem;result={}
    category=re.match(r'^(game|movie|series|anime|cartoon)[ _-]+',stem,re.I)
    if category:result['category']=category[1].lower();stem=stem[category.end():]
    elif scope=='games':result['category']='game'
    for provider,pattern in [('steam',r'(?:^|[ _-])steam(?:_?appid)?[ _-]+([1-9][0-9]*)(?:$|[ _-])'),('rawg',r'(?:^|[ _-])rawg[ _-]+([1-9][0-9]*)(?:$|[ _-])'),('tvmaze',r'(?:^|[ _-])tvmaze[ _-]+([1-9][0-9]*)(?:$|[ _-])'),('omdb',r'(?:^|[ _-])(?:imdb[ _-]+)?(tt[0-9]{7,12})(?:$|[ _-])'),('tmdb',r'(?:^|[ _-])tmdb[ _-]+(movie|tv)[ _-]+([1-9][0-9]*)(?:$|[ _-])')]:
        found=re.search(pattern,stem,re.I)
        if found:result.setdefault('source_ids',{})[provider]=found[1].lower()+':'+found[2] if provider=='tmdb' else found[1].lower()
    internal=re.fullmatch(r'(?:work|item|id)[ _-]+([1-9][0-9]*)',stem,re.I)
    if internal:result['item_id']=int(internal[1])
    year=re.search(r'[ _(\[-]+((?:18|19|20)[0-9]{2})[)\]]?$',stem)
    if year:result['year']=int(year[1]);stem=stem[:year.start()]
    result['title']=stem.replace('_',' ').strip()
    return result


class PosterPacks:
    def __init__(self,service):
        self.service=service;self.store=service.store;self._lock=threading.RLock();self._session=None

    def _index(self):
        with self.store._connection() as c:
            items={row['id']:dict(row) for row in c.execute('SELECT id,title,original_title,release_year,category,source_provider,source_id,cover_path,cover_mode FROM library_items')}
            identities={};origins={};aliases={};previous=history.portable(c)
            for item in items.values():
                for row in [item,*previous.get(item['id'],[])]:
                    if row.get('source_provider') and row.get('source_id'):identities.setdefault((row['source_provider'],str(row['source_id'])),set()).add(item['id'])
                    for name in (row.get('title',''),row.get('original_title','')):
                        if name:aliases.setdefault(title_key(name),set()).add(item['id'])
            for row in game_sources.read(c):identities.setdefault((row['provider'],row['source_id']),set()).add(row['item_id'])
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='transfer_origins'").fetchone():origins={r['origin']:r['item_id'] for r in c.execute('SELECT * FROM transfer_origins')}
            states=posters.states(c,list(items))
        return items,identities,origins,aliases,states

    def _match(self,meta,index,scope):
        items,ids,origins,aliases,_=index
        category=meta.get('category')
        if category is not None and category not in ('game','movie','series','anime','cartoon'):return None,'Invalid category'
        year=meta.get('year')
        if year is not None and (type(year) is not int or not 1800<=year<=2100):return None,'Invalid year'
        strong=[]
        internal=meta.get('item_id')
        if internal is not None:
            if type(internal) is not int or internal<=0:return None,'Invalid work ID'
            if internal not in items:return None,'Work ID not found'
            strong.append({internal})
        uuid=meta.get('work_uuid') or meta.get('export_id')
        if uuid:
            if not isinstance(uuid,str) or not re.fullmatch(r'[a-f0-9]{64}',uuid):return None,'Invalid work UUID'
            if uuid not in origins:return None,'Work UUID not found'
            strong.append({origins[uuid]})
        if meta.get('source_ids') is not None and not isinstance(meta['source_ids'],dict):return None,'Invalid source IDs'
        source_ids=dict(meta.get('source_ids') or {})
        for field,provider in [('steam_appid','steam'),('rawg_id','rawg'),('imdb_id','omdb'),('tvmaze_id','tvmaze'),('tmdb_id','tmdb')]:
            if meta.get(field) is not None:
                value=str(meta[field])
                if provider=='tmdb' and ':' not in value:
                    typ=meta.get('tmdb_type') or ('tv' if category=='series' else 'movie' if category in ('movie','cartoon') else None)
                    if typ not in ('tv','movie'):return None,'TMDB movie/tv type required'
                    value=typ+':'+value
                if provider in source_ids and str(source_ids[provider])!=value:return None,'Conflicting source IDs'
                source_ids[provider]=value
        for provider,key in source_ids.items():
            if provider not in ('steam','rawg','omdb','tmdb','tvmaze') or not isinstance(key,(str,int)) or isinstance(key,bool):return None,'Invalid source ID'
            found=ids.get((provider,str(key)),set())
            if found:strong.append(found)
        if source_ids and not strong:return None,'Source ID not found'
        names={title_key(meta[k]) for k in ('title','original_title') if isinstance(meta.get(k),str) and meta[k].strip()}
        candidates=set.intersection(*strong) if strong else set().union(*(aliases.get(name,set()) for name in names)) if names else set()
        candidates={i for i in candidates if (not category or items[i]['category']==category) and (scope!='games' or items[i]['category']=='game') and (scope!='screen' or items[i]['category']!='game')}
        if year is not None:candidates={i for i in candidates if items[i]['release_year']==year or strong and items[i]['release_year'] is None}
        if internal is not None and names:candidates={i for i in candidates if names & {title_key(items[i]['title']),title_key(items[i]['original_title'])}}
        if len(candidates)!=1:return None,'Ambiguous match' if len(candidates)>1 else 'No matching work or conflicting identifiers'
        return candidates.pop(), 'Saved identity' if strong else 'Exact title, year and category'

    def prepare(self,folder,rescan=False):
        folder=Path(folder)
        if not folder.is_dir() or linked(folder):raise ValidationError('Choose an available poster folder, without links.')
        index=self._index();entries=[];queue=[folder];visited=0
        while queue:
            current=queue.pop();visited+=1
            if visited>MAX_FILES:raise ValidationError('Too many folders in the poster pack.')
            manifest=current/'manifest.json'
            if manifest.exists():
                if linked(manifest) or manifest.stat().st_size>MAX_MANIFEST:raise ValidationError('The poster manifest is too large or linked.')
                from .transfer import read_json
                data=read_json(manifest.read_bytes())
                if not isinstance(data,dict) or type(data.get('version')) is not int or data['version']!=1 or not isinstance(data.get('items'),list):raise ValidationError('Use a version 1 poster manifest with an items list.')
                for meta in data['items']:
                    if not isinstance(meta,dict):raise ValidationError('Invalid poster manifest entry.')
                    file=safe_file(current,meta.get('file'));entries.append((file,meta))
            else:
                for path in sorted(current.iterdir()):
                    visited+=1
                    if visited>2*MAX_FILES:raise ValidationError('Too many entries in the poster folder.')
                    if linked(path):continue
                    if path.is_dir():queue.append(path)
                    elif path.suffix.lower() in SUFFIXES:entries.append((path,None))
            if len(entries)+len(queue)>MAX_FILES:raise ValidationError('A poster pack supports up to 20,000 files.')
        rows=[];seen=set();total=0;assigned={};registered_paths={}
        for i,s in index[4].items():
            if s['paths'].get('generated'):registered_paths.setdefault(s['paths']['generated'],[]).append(i)
        for file,meta in entries:
            scope=next((p for p in file.relative_to(folder).parts[:-1] if p in ('screen','games')),None)
            if folder.name in ('screen','games'):scope=folder.name
            name=file.relative_to(folder).as_posix();row={'file':name,'state':'skipped','reason':'','item_id':None}
            try:
                if file in seen:raise ValidationError('Duplicate file entry')
                seen.add(file)
                if not file.is_file() or file.stat().st_size>MAX_BYTES:raise ValidationError('Image missing or too large')
                total+=file.stat().st_size
                if total>MAX_TOTAL:raise ValidationError('The poster pack exceeds 256 MB')
                data=file.read_bytes();image_info(data,file.suffix);digest=hashlib.sha256(data).hexdigest()
                # Imported canonical files already have a reliable saved association.
                relative=file.resolve().relative_to(self.service.covers.root).as_posix() if file.resolve().is_relative_to(self.service.covers.root) else None
                registered=registered_paths.get(relative,[])
                item_id,reason=(registered[0],'Already registered') if len(registered)==1 else self._match(meta if meta is not None else filename_metadata(file,scope),index,scope)
                row.update(item_id=item_id,reason=reason)
                if item_id:
                    row['title']=index[0][item_id]['title'];old=index[4][item_id]['paths'].get('generated')
                    if item_id in assigned:
                        row['reason']='More than one poster targets this work'
                        assigned[item_id].update(state='skipped',reason=row['reason'])
                    elif old and self.service.covers.available(old):
                        row['reason']='Already imported' if hashlib.sha256((self.service.covers.root/old).read_bytes()).hexdigest()==digest else 'Existing generated cover kept'
                    else:
                        row.update(state='ready',sha256=digest,path=file,category=index[0][item_id]['category'],revision=index[0][item_id])
                        assigned[item_id]=row
            except (OSError,ValueError,ValidationError) as error:row['reason']=str(error)
            rows.append(row)
        with self._lock:
            token=uuid4().hex;self._session={'token':token,'rows':rows,'time':time.monotonic(),'folder':folder}
            return {'token':token,'total':len(rows),'matched':sum(r['state']=='ready' for r in rows),'skipped':sum(r['state']!='ready' for r in rows),'rows':[{k:v for k,v in row.items() if k not in ('path','sha256','revision','category')} for row in rows[:100]],'more':max(0,len(rows)-100)}

    def commit(self,token,confirmed=False):
        if confirmed is not True:raise ValidationError('Confirm the poster import first.')
        with self._lock:
            s=self._session
            if not s or s['token']!=token or time.monotonic()-s['time']>1800:raise ValidationError('This preview expired. Choose the folder again.')
            saved=0;failed=0
            for row in s['rows']:
                if row['state']!='ready':continue
                try:
                    path=row['path'];safe_file(s['folder'],path.relative_to(s['folder']).as_posix())
                    if path.stat().st_size>MAX_BYTES:raise ValidationError('Image changed after preview')
                    data=path.read_bytes()
                    if hashlib.sha256(data).hexdigest()!=row['sha256']:raise ValidationError('Image changed after preview')
                    current=self.store.get_item(row['item_id'])
                    if any(current[k]!=row['revision'][k] for k in ('title','original_title','release_year','category','source_provider','source_id')):raise ValidationError('Work changed after preview')
                    local=self.service.covers.store_variant(data,path.suffix,'generated',row['category'])
                    if self.service.save(row['item_id'],'generated',local,replace=False,expected=row['revision']):saved+=1
                    else:failed+=1
                except (OSError,ValidationError,RecordNotFound):failed+=1
            self._session=None
            return {'imported':saved,'skipped':len(s['rows'])-saved,'failed':failed}
