"""SQLite catalog, lossless asset identity and deterministic project exports."""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
from datetime import datetime, timezone
from .checkfiles import portable_leaf

VERSION = 2
KINDS = {ext: kind for kind, exts in {
    'Image':'png jpg jpeg gif webp tif tiff svg raw dng psd avif heic',
    'Audio':'aac aif aiff flac m4a mp3 ogg wav',
    'Video':'mov mp4 m4v mkv webm avi',
    'Document':'pdf txt md odt docx',
    'Design':'ai indd blend fig kra ora',
}.items() for ext in exts.split()}
class Problem(ValueError): pass

def clean(value, label='Value', maximum=512, required=True):
    if not isinstance(value, str): raise Problem(f'{label} must be text.')
    value = value.strip()
    if required and not value: raise Problem(f'{label} is required.')
    if len(value)>maximum or any(ord(c)<32 and c not in '\n\t' for c in value): raise Problem(f'{label} is invalid or too long (limit {maximum}).')
    return value

SCHEMA = """
        CREATE TABLE roots(id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, folder TEXT NOT NULL UNIQUE, active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)));
        CREATE TABLE assets(id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL, size INTEGER NOT NULL, creator TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '', terms TEXT NOT NULL DEFAULT '', credit TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '', rev INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE locations(root INTEGER NOT NULL REFERENCES roots(id), path TEXT NOT NULL, asset TEXT NOT NULL REFERENCES assets(id), present INTEGER NOT NULL, PRIMARY KEY(root,path));
        CREATE INDEX locations_asset ON locations(asset,present);
        CREATE TABLE projects(id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE);
        CREATE TABLE uses(id INTEGER PRIMARY KEY AUTOINCREMENT, project INTEGER NOT NULL REFERENCES projects(id), asset TEXT NOT NULL REFERENCES assets(id), placement TEXT NOT NULL, UNIQUE(project,asset,placement));
        CREATE INDEX uses_asset ON uses(asset);
        CREATE TABLE editions(id INTEGER PRIMARY KEY, project INTEGER NOT NULL REFERENCES projects(id), label TEXT NOT NULL COLLATE NOCASE, created TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(project,label));
"""
EXPECTED_TABLES={'roots','assets','locations','projects','uses','editions'}

def path_identity(folder, relative=''):
    return os.path.normcase(os.path.normpath(os.path.join(folder,relative)))

def overlaps(left,right):
    a,b=Path(path_identity(left)),Path(path_identity(right))
    try:return a.is_relative_to(b) or b.is_relative_to(a)
    except ValueError:return False

def legacy_overlaps(db):
    roots=db.execute('SELECT id,name,folder FROM roots WHERE active=1 ORDER BY name').fetchall()
    return [(a['name'],b['name']) for i,a in enumerate(roots) for b in roots[i+1:] if overlaps(a['folder'],b['folder'])]

def connect(path):
    db=sqlite3.connect(path, timeout=15)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.create_function('catalog_path',2,path_identity,deterministic=True)
    def check_tables():
        actual={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not EXPECTED_TABLES.issubset(actual):raise Problem('Not a Creditloom catalog.')
    try:
        version=db.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0,1,VERSION):raise Problem('Unknown catalog version. Use a compatible Creditloom release.')
        # New database or migration: recheck after taking the write lock. Opening a
        # second application on the same fresh database cannot create a second schema.
        if version<VERSION:
            with db:
                db.execute('BEGIN IMMEDIATE')
                version=db.execute('PRAGMA user_version').fetchone()[0]
                if version==0:
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():raise Problem('Not a Creditloom catalog.')
                    for statement in SCHEMA.split(';'):
                        if statement.strip():db.execute(statement)
                elif version==1:
                    check_tables()
                    db.execute('ALTER TABLE roots ADD COLUMN active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))')
                elif version!=VERSION:raise Problem('Unknown catalog version.')
                db.execute('PRAGMA user_version=2')
        check_tables()
        return db
    except BaseException:
        db.close();raise

def digest(path):
    with path.open('rb') as f:
        before=os.fstat(f.fileno())
        h=hashlib.sha256()
        for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
        after=os.fstat(f.fileno())
    if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns): raise Problem('A source changed during scanning. Retry when the folder is stable.')
    return h.hexdigest(),before.st_size

def scan(db, folder, name, rebind=False):
    folder=Path(folder).expanduser().resolve(strict=True)
    name=clean(name,'Collection name',100)
    if not folder.is_dir(): raise Problem('Source must be a folder.')
    seen=0; added=0
    def fail(exc): raise exc
    # Take the writer before checking any names or paths. A complete walk, root
    # registration and tombstones commit together. No stale preflight or partial update.
    with db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT * FROM roots WHERE name=?',(name,)).fetchone()
        if row and path_identity(row['folder'])!=path_identity(str(folder)) and not rebind:
            raise Problem('This collection belongs to another folder. Check it or use --rebind.')
        for other in db.execute('SELECT * FROM roots').fetchall():
            if row and other['id']==row['id']:continue
            if path_identity(other['folder'])==path_identity(str(folder)):
                raise Problem(f"Already indexed as {other['name']}. Use the original collection name.")
            if other['active'] and overlaps(str(folder),other['folder']):
                raise Problem(f"Source folder overlaps {other['name']}. Choose a non-overlapping folder or retire/rebind that collection first.")
        db.execute('INSERT INTO roots(name,folder,active) VALUES(?,?,1) ON CONFLICT(name) DO UPDATE SET folder=excluded.folder,active=1',(name,str(folder)))
        rid=db.execute('SELECT id FROM roots WHERE name=?',(name,)).fetchone()[0]
        db.execute('UPDATE locations SET present=0 WHERE root=?',(rid,))
        for base, dirs, files in os.walk(folder,topdown=True,onerror=fail,followlinks=False):
            base=Path(base)
            dirs[:]=sorted(x for x in dirs if not x.startswith('.') and not (base/x).is_symlink())
            for fn in sorted(files):
                p=base/fn; kind=KINDS.get(p.suffix.lower().lstrip('.'))
                if not kind or fn.startswith('.') or p.is_symlink() or not p.is_file(): continue
                key,size=digest(p)
                added+=db.execute('INSERT OR IGNORE INTO assets(id,title,kind,size) VALUES(?,?,?,?)',(key,p.stem,kind,size)).rowcount
                db.execute('INSERT INTO locations VALUES(?,?,?,1) ON CONFLICT(root,path) DO UPDATE SET asset=excluded.asset,present=1',(rid,p.relative_to(folder).as_posix(),key))
                seen+=1
        result={'files':seen,'new_assets':added,'missing_locations':db.execute('SELECT count(*) FROM locations WHERE root=? AND present=0',(rid,)).fetchone()[0]}
    return result

def retire(db,name,expected_folder=None):
    name=clean(name,'Collection name',100)
    with db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT * FROM roots WHERE name=?',(name,)).fetchone()
        if not row:raise Problem('Collection not found.')
        if expected_folder is not None and row['folder']!=expected_folder:raise Problem('Source moved since this confirmation. Reopen Sources and check the current folder.')
        db.execute('UPDATE locations SET present=0 WHERE root=?',(row['id'],))
        db.execute('UPDATE roots SET active=0 WHERE id=?',(row['id'],))


def record(db,key):
    a=db.execute('SELECT * FROM assets WHERE id=?',(key,)).fetchone()
    if not a: raise Problem('Asset not found.')
    return dict(a)

def places(db,key):
    return [dict(r) for r in db.execute('SELECT roots.name,locations.path,locations.present,roots.active FROM locations JOIN roots ON roots.id=root WHERE asset=? ORDER BY roots.name,path',(key,))]

def annotate(db,key,rev,fields):
    data={k:clean(fields.get(k,''),k.title(),1024 if k!='title' else 240,k=='title') for k in ('title','creator','source','terms','credit','tags')}
    try: revision=int(rev)
    except (ValueError,TypeError): raise Problem('Invalid revision.')
    with db:
        row=db.execute('UPDATE assets SET title=:title,creator=:creator,source=:source,terms=:terms,credit=:credit,tags=:tags,rev=rev+1 WHERE id=:id AND rev=:rev',{**data,'id':key,'rev':revision})
        if not row.rowcount:raise Problem('This asset changed in another tab or no longer exists. Reopen it before saving.')

def search(db,q='',kind='',status='',page=1,limit=45):
    if kind and kind not in set(KINDS.values()):raise Problem('Unknown media type.')
    if status not in ('','missing','uncredited','copies'):raise Problem('Unknown status filter.')
    q=clean(q,'Search',200,False); clauses=[]; args=[]
    for part in q.split():
        term='%'+part.replace('!','!!').replace('%','!%').replace('_','!_')+'%'
        clauses.append("""(a.title LIKE ? ESCAPE '!' OR a.creator LIKE ? ESCAPE '!' OR a.tags LIKE ? ESCAPE '!' OR EXISTS(SELECT 1 FROM locations x JOIN roots rr ON rr.id=x.root WHERE x.asset=a.id AND (x.path LIKE ? ESCAPE '!' OR rr.name LIKE ? ESCAPE '!')))""")
        args+= [term]*5
    if kind:clauses.append('kind=?');args.append(kind)
    if status=='missing':clauses.append('NOT EXISTS(SELECT 1 FROM locations x WHERE x.asset=a.id AND present=1)')
    if status=='uncredited':clauses.append("(credit='' OR terms='' OR source='')")
    if status=='copies':clauses.append('(SELECT count(DISTINCT catalog_path(rr.folder,x.path)) FROM locations x JOIN roots rr ON x.root=rr.id WHERE x.asset=a.id AND x.present=1 AND rr.active=1)>1')
    where=' WHERE '+' AND '.join(clauses) if clauses else ''
    count=db.execute('SELECT count(*) FROM assets a'+where,args).fetchone()[0]
    page=min(max(int(page),1),max(1,(count+limit-1)//limit))
    rows=db.execute('''SELECT a.*, (SELECT count(DISTINCT catalog_path(rr.folder,x.path)) FROM locations x JOIN roots rr ON x.root=rr.id WHERE x.asset=a.id AND x.present=1 AND rr.active=1) AS copies, (SELECT count(*) FROM uses u WHERE u.asset=a.id) AS uses FROM assets a'''+where+' ORDER BY a.title COLLATE NOCASE,a.id LIMIT ? OFFSET ?',args+[limit,(page-1)*limit])
    return [dict(r) for r in rows],count,page

def project(db,pid):
    p=db.execute('SELECT * FROM projects WHERE id=?',(pid,)).fetchone()
    if not p: raise Problem('Project not found.')
    return dict(p)

def new_project(db,name):
    with db:
        try:return db.execute('INSERT INTO projects(name) VALUES(?)',(clean(name,'Project name',120),)).lastrowid
        except sqlite3.IntegrityError:raise Problem('A project with this name already exists.')

def add_use(db,pid,key,placement):
    project(db,pid); record(db,key); placement=clean(placement,'Placement',240)
    with db:
        try:return db.execute('INSERT INTO uses(project,asset,placement) VALUES(?,?,?)',(pid,key,placement)).lastrowid
        except sqlite3.IntegrityError:raise Problem('This placement already exists.')

def remove_use(db,pid,uid):
    with db:
        if not db.execute('DELETE FROM uses WHERE project=? AND id=?',(pid,uid)).rowcount:raise Problem('Placement not found.')

def manifest(db,pid):
    pr=project(db,pid)
    rows=db.execute("""SELECT u.id uid,placement,a.id digest,title,kind,size,credit,source,terms,creator,(SELECT count(DISTINCT catalog_path(rr.folder,l.path)) FROM locations l JOIN roots rr ON l.root=rr.id WHERE l.asset=a.id AND l.present=1 AND rr.active=1) copies FROM uses u JOIN assets a ON a.id=u.asset WHERE project=? ORDER BY u.id""",(pid,))
    records=[]
    for row in rows:
        x=dict(row);issues=[k for k in ('credit','source','terms') if not x[k]]
        if not x['copies']:issues.append('offline')
        x['issues']=issues;records.append(x)
    return {'format':'creditloom-project/v1','project':pr['name'],'placements':records}

def credits(m):
    lines=[]; seen=set()
    for x in m['placements']:
        k=x['digest']
        if k in seen:continue
        seen.add(k);lines.append(f"{x['title']} — {x['credit'] or '[credit missing]'}\n  Source: {x['source'] or '[missing]'}\n  Terms: {x['terms'] or '[missing]'}")
    return f"{m['project']}\n{'='*len(m['project'])}\n\n"+'\n\n'.join(lines)+'\n'

def csv_export(m):
    f=io.StringIO(newline='');w=csv.writer(f);keys=('placement','title','creator','credit','source','terms','digest','issues');w.writerow(keys)
    def cell(v):
        s='; '.join(v) if isinstance(v,list) else str(v)
        return "'"+s if s.lstrip().startswith(('=','+','-','@')) or s.startswith(('\t','\r','\n')) else s
    for x in m['placements']:w.writerow([cell(x[k]) for k in keys])
    return f.getvalue()

def freeze(db,pid,label):
    label=clean(label,'Edition label',100)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if legacy_overlaps(db):raise Problem('This older catalog has overlapping sources. Retire or rebind the redundant collections before locking a new edition.')
        m=manifest(db,pid)
        if not m['placements'] or any(x['issues'] for x in m['placements']):raise Problem('Resolve missing notes/files and add a placement before locking an edition.')
        # A positive last-scan count is not proof the disk is still connected.
        for key in {x['digest'] for x in m['placements']}:
            valid=False
            for r in db.execute('SELECT folder,path FROM locations JOIN roots ON roots.id=root WHERE asset=? AND present=1',(key,)):
                path=portable_leaf(r[0],r[1])
                if path:
                    try:
                        if digest(path)[0]==key:valid=True;break
                    except (OSError,Problem):pass
            if not valid:raise Problem('One or more source files moved or changed since the last scan. Rescan the source folder before locking.')
        try:return db.execute('INSERT INTO editions(project,label,created,body) VALUES(?,?,?,?)',(pid,label,datetime.now(timezone.utc).isoformat(timespec='seconds'),json.dumps(m,ensure_ascii=False,sort_keys=True))).lastrowid
        except sqlite3.IntegrityError:raise Problem('This edition label already exists.')

def edition(db,pid,eid):
    e=db.execute('SELECT * FROM editions WHERE project=? AND id=?',(pid,eid)).fetchone()
    if not e:raise Problem('Edition not found.')
    return dict(e)

def changes(old,new):
    a={x['uid']:x for x in old['placements']}; b={x['uid']:x for x in new['placements']};out=[]
    for k in sorted(a.keys()|b.keys()):
        if k not in a:out.append(('Added',b[k]['placement'],''))
        elif k not in b:out.append(('Removed',a[k]['placement'],''))
        else:
            fields=[f for f in a[k] if a[k][f]!=b[k].get(f)]
            if fields:out.append(('Changed',b[k]['placement'],', '.join(fields)))
    return out

