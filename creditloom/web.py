"""Server-rendered local UI. All mutations use local-only POST forms."""
import hashlib
import html
import json
import secrets
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs,urlencode,urlsplit
from . import catalog as c
from .checkfiles import portable_leaf

def esc(x):return html.escape(str(x),quote=True)
def link(path,text):return f'<a href="{esc(path)}">{esc(text)}</a>'
def url(path,**q):return path+'?'+urlencode(q)
def asset_url(k):return url('/asset',id=k)
def project_url(p):return url('/project',id=p)
def hidden(k,v):return f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">'
def form(route,token,fields,body):return f'<form method="post" action="{route}">'+hidden('token',token)+''.join(hidden(k,v) for k,v in fields.items())+body+'</form>'
def field(name,label,value='',req=False):
    return f'<label>{esc(label)}<input name="{name}" value="{esc(value)}" '+('required ' if req else '')+'></label>'
def choice(name,label,opts,val=''):
    return f'<label>{esc(label)}<select name="{name}" aria-label="{esc(label)}">'+''.join(f'<option value="{esc(k)}"'+(' selected' if str(k)==str(val) else '')+'>'+esc(v)+'</option>' for k,v in opts)+'</select></label>'
def layout(title,body):
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(title)} · Creditloom</title><link rel="stylesheet" href="/style.css"></head><body><a class="skip" href="#main">Skip to workspace</a><header><a class="brand" href="/">Creditloom.</a><nav aria-label="Workspace"><a href="/">Asset index</a>　<a href="/projects">Cue sheets</a>　<a href="/sources">Sources</a></nav></header><main class="wrap" id="main">{body}<footer>Creditloom · Local catalog · Originals are never modified</footer></main></body></html>'''
def head(k,t):return f'<div class="kicker">{esc(k)}</div><h1>{esc(t)}</h1>'
def photo(db,a,big=False):
    paths=c.places(db,a['id'])
    for p in paths:
        if p['active'] and p['present'] and Path(p['path']).suffix.lower() in ('.png','.jpg','.jpeg','.webp','.gif') and a['size']<=8*1024*1024:
            return f'<img class="{"bigplate" if big else "thumb"}" src="{esc(url("/preview",id=a["id"]))}" alt="{esc(a["title"]) if big else ""}" loading="lazy">'
    return f'<span class="{"plate-label" if big else "thumb kind"}">{esc(a["kind"] if big else a["kind"][:3].upper())}</span>'
def index(db,t,q):
    query=q.get('q','');kind=q.get('kind','');status=q.get('status','')
    rows,count,page=c.search(db,query,kind,status,int(q.get('page',1)))
    body=head('Production library','Asset index')
    body+='<form class="tools" action="/" method="get">'+field('q','Find title, creator, tag or path',query)+choice('kind','Media type',[('','All media')]+[(x,x) for x in sorted(set(c.KINDS.values()))],kind)+choice('status','Show',[('','All records'),('uncredited','Missing notes'),('missing','Missing at last scan'),('copies','Multiple copies')],status)+'<button>Find</button>'+link('/','Clear')+'</form>'
    body+='<div class="split"><section><div class="strip"><h2>Catalog records</h2>'+f'<span class="count">{count:,} matched</span></div>'
    for a in rows:
        status_text='Missing at scan' if not a['copies'] else ('Needs notes' if not all(a[k] for k in ('credit','source','terms')) else 'Notes filled')
        body+='<div class="row">'+photo(db,a)+'<div>'+link(asset_url(a['id']),a['title'])+f'<span class="sub">{esc(a["kind"])} · {a["uses"]} placement'+('s' if a["uses"]!=1 else '')+'</span></div>'+f'<span class="by sub">{esc(a["creator"] or "Creator not recorded")}</span><span class="status '+('warning' if status_text!='Notes filled' else '')+'">'+status_text+'</span></div>'
    if not rows:body+='<p class="note">'+('No matches. Clear the filters or try a filename.' if query or kind or status else 'Your index is empty. Add a source folder on the Sources page.')+'</p>'
    if count>45:
        body+='<nav class="links" aria-label="Catalog pages">'
        for n,label in ((page-1,'Previous'),(page+1,'Next')):
            if 1<=n<=(count+44)//45:body+=link(url('/',q=query,kind=kind,status=status,page=n),label)
        body+=f' Page {page} of {(count+44)//45}</nav>'
    body+='</section><aside class="section"><h2>Source folders</h2>'
    for r in db.execute('SELECT r.name,r.active,COUNT(l.asset) n,SUM(l.present) online FROM roots r LEFT JOIN locations l ON l.root=r.id GROUP BY r.id ORDER BY r.name'):
        body+=f'<div class="ledger"><strong>{esc(r["name"])}</strong><span class="mono">'+(f'{r["online"] or 0} last seen' if r['active'] else 'RETIRED')+'</span></div>'
    body+='<p>'+link('/sources','Manage source folders →')+'</p><p class="quiet">Rescan after moving files. Matching bytes keep the original credit record.</p><div class="section"><h2>Production cue sheets</h2><p>Place assets in a project, resolve credit gaps, then lock a dated edition.</p>'+link('/projects','Open cue sheets')+'</div></aside></div>'
    return layout('Asset index',body)

def asset(db,t,q):
    a=c.record(db,q.get('id','')); k=a['id']
    body='<p class="crumb">'+link('/','Asset index')+' / Record</p>'+head(a['kind']+' record',a['title'])
    body+='<div class="split"><section>'+photo(db,a,True)+'<h2>Source locations</h2><ul>'+''.join('<li>'+esc(p['name'])+' / '+esc(p['path'])+' <span class="mono">'+('RETIRED' if not p['active'] else 'LAST SEEN' if p['present'] else 'MISSING')+'</span></li>' for p in c.places(db,k))+'</ul>'+f'<p class="sub">Exact bytes: {a["size"]:,} · SHA-256 <code>{esc(k)}</code></p>'
    body+='<h2>Where it appears</h2>'
    uses=db.execute('SELECT p.id,name,placement FROM uses u JOIN projects p ON p.id=u.project WHERE asset=? ORDER BY name,placement',(k,)).fetchall()
    body+='<ul>'+''.join('<li>'+link(project_url(u['id']),u['name'])+' / '+esc(u['placement'])+'</li>' for u in uses)+'</ul>' if uses else '<p class="quiet">Not yet used in a cue sheet.</p>'
    ps=db.execute('SELECT id,name FROM projects ORDER BY name').fetchall()
    body+=form('/place',t,{'asset':k},'<div class="fields">'+choice('project','Cue sheet',[(v[0],v[1]) for v in ps])+field('placement','Placement (for example Page 06 / figure 2)','',True)+'<button>Add placement</button></div>') if ps else link('/projects','Create a cue sheet to place this asset')
    body+='</section><aside class="section"><h2>Credit record</h2><p class="quiet">Notes describe this exact file, across all copies. Verify the intended use yourself.</p>'+form('/annotate',t,{'id':k,'rev':a['rev']},'<div class="fields">'+''.join(field(x,l,a[x],x=='title') for x,l in [('title','Title'),('creator','Creator'),('tags','Tags (comma-separated)'),('source','Source reference'),('terms','Usage terms / permission note'),('credit','Publishable credit line')])+'<button>Save credit record</button></div>')+'</aside></div>'
    return layout(a['title'],body)

def sources(db,t,q):
    body=head('Catalog setup','Source folders')+'<div class="split"><section><h2>Indexed folders</h2>'
    roots=list(db.execute('SELECT id,name,folder,active FROM roots ORDER BY name'))
    overlaps=c.legacy_overlaps(db)
    if overlaps:body+='<p class="note error">Overlapping sources in this older catalog: '+esc('; '.join(' / '.join(pair) for pair in overlaps))+'. Retire or explicitly rebind a redundant collection to resume locking editions.</p>'
    if not roots:body+='<p class="note">No sources yet. Choose a folder of your own media to build the index.</p>'
    for r in roots:
        body+='<div class="ledger"><strong>'+esc(r['name'])+('' if r['active'] else ' (retired)')+'</strong><p class="quiet">'+esc(r['folder'])+'</p>'+form('/rescan',t,{'id':r['id']},'<button class="secondary">'+('Rescan folder' if r['active'] else 'Resume indexing')+'</button>')+(link(url('/retire',id=r['id']),'Retire collection') if r['active'] else '')+'</div>'
    body+='</section><aside class="section"><h2>Add a source</h2><p class="quiet">Paste the full path to a folder on this computer. Creditloom reads supported media recursively. It never moves, uploads or renames originals.</p>'+form('/scan',t,{},'<div class="fields">'+field('name','Collection name','',True)+field('folder','Absolute folder path','',True)+'<button>Index folder</button></div>')+'<p class="sub">Hidden files and symbolic links are skipped. Large folders may take a while: every file is checked by content.</p></aside></div>'
    return layout('Source folders',body)

def confirm_retire(db,t,q):
    row=db.execute('SELECT id,name,folder,active FROM roots WHERE id=?',(int(q['id']),)).fetchone()
    if not row or not row['active']:raise c.Problem('Active collection not found.')
    return layout('Retire source',head('Sources','Retire '+row['name'])+'<p class="note">Stops indexing this collection and marks its location records retired. The media files, asset notes, placements and locked editions remain intact. Resume indexing later using the same collection.</p><p>'+esc(row['folder'])+'</p>'+form('/retire',t,{'id':row['id'],'folder':row['folder']},'<button>Retire collection, keep records</button>')+'<p>'+link('/sources','Cancel and return to sources')+'</p>')

def projects(db,t,q):
    body=head('Production desk','Cue sheets')+'<div class="split"><section><h2>Projects</h2>'
    rows=db.execute('SELECT p.*,count(u.id) n FROM projects p LEFT JOIN uses u ON u.project=p.id GROUP BY p.id ORDER BY name COLLATE NOCASE').fetchall()
    for r in rows:body+='<div class="ledger"><strong>'+link(project_url(r['id']),r['name'])+'</strong><span class="mono">'+str(r['n'])+' placements</span></div>'
    if not rows:body+='<p class="note">Start with a production name. Add a placement from any asset record.</p>'
    body+='</section><aside class="section"><h2>New cue sheet</h2>'+form('/new',t,{},'<div class="fields">'+field('name','Project name','',True)+'<button>Create cue sheet</button></div>')+'</aside></div>'
    return layout('Cue sheets',body)

def sheet(db,t,q):
    p=int(q['id']);m=c.manifest(db,p);gaps=sum(bool(x['issues']) for x in m['placements'])
    body='<p class="crumb">'+link('/projects','Cue sheets')+' / Working copy</p>'+head('Working cue sheet',m['project'])
    body+='<div class="split"><section><div class="strip"><h2>Placement list</h2>'+link('/','Place more assets →')+'</div>'
    for x in m['placements']:
        body+='<div class="ledger"><strong>'+esc(x['placement'])+'</strong><p>'+link(asset_url(x['digest']),x['title'])+'</p>'+form('/unplace',t,{'project':p,'uid':x['uid']},'<button class="secondary">Remove placement</button>')+'<span class="quiet">'+esc(x['credit'] or 'No credit line')+'</span>'+('<span class="status warning">Resolve: '+esc(', '.join(x['issues']))+'</span>' if x['issues'] else '')+'</div>'
    if not m['placements']:body+='<p class="note">No placements yet. Open an asset in the index and add it to this cue sheet.</p>'
    body+='</section><aside class="section"><h2>Handoff</h2>'+f'<p class="note">{gaps} of {len(m["placements"])} placements have missing notes or files.</p><p class="quiet">Working exports can include incomplete records. Lock an edition to preserve an unchanged copy.</p><nav class="links">'
    for kind,label in [('json','Manifest'),('csv','CSV'),('txt','Credits')]:body+=link(url('/export',project=p,fmt=kind),label)
    body+='</nav><h2>Locked editions</h2>'
    for e in db.execute('SELECT id,label,created FROM editions WHERE project=? ORDER BY id DESC',(p,)):
        body+='<div class="ledger">'+link(url('/edition',project=p,id=e['id']),e['label'])+'<span class="sub">'+esc(e['created'][:10])+'</span></div>'
    if c.legacy_overlaps(db):body+='<p class="note error">Resolve overlapping legacy source folders before locking. '+link('/sources','Review sources')+'</p>'
    elif m['placements'] and not gaps:body+=form('/freeze',t,{'project':p},'<div class="fields">'+field('label','Edition label','',True)+'<button>Lock edition</button></div>')
    else:body+='<p class="quiet">Locking becomes available once every placement has a source, terms, credit and an indexed copy. Locking also checks the actual bytes on disk.</p>'
    body+='</aside></div>';return layout(m['project'],body)

def edition_view(db,t,q):
    p=int(q['project']);e=c.edition(db,p,int(q['id']));m=json.loads(e['body']);ch=c.changes(m,c.manifest(db,p))
    body='<p class="crumb">'+link(project_url(p),m['project'])+' / Locked edition</p>'+head('Locked '+e['created'],e['label'])+'<div class="split"><section><h2>Saved credits</h2><pre>'+esc(c.credits(m))+'</pre></section><aside class="section"><h2>Working-copy changes</h2>'
    body+=('<ul>'+''.join('<li>'+esc(' · '.join(z for z in row if z))+'</li>' for row in ch)+'</ul>') if ch else '<p>No changes since this edition.</p>'
    body+='<h2>Export this edition</h2><nav class="links">'+''.join(link(url('/export',project=p,edition=e['id'],fmt=k),label) for k,label in [('json','Manifest'),('csv','CSV'),('txt','Credits')])+'</nav></aside></div>'
    return layout(e['label'],body)

def preview(db,k):
    a=c.record(db,k)
    if a['size']>8*1024*1024:return None
    for r in db.execute('SELECT folder,path FROM locations JOIN roots ON root=roots.id WHERE asset=? AND present=1 ORDER BY roots.name,path',(k,)):
        f=portable_leaf(r[0],r[1])
        try:
            if not f:continue
            with f.open('rb') as fp: data=fp.read(a['size']+1)
        except OSError:continue
        if len(data)!=a['size'] or hashlib.sha256(data).hexdigest()!=k:continue
        for mime,magic in [('image/png',b'\x89PNG\r\n\x1a\n'),('image/jpeg',b'\xff\xd8\xff'),('image/gif',b'GIF87a'),('image/gif',b'GIF89a')]:
            if data.startswith(magic):return mime,data
        if data.startswith(b'RIFF') and data[8:12]==b'WEBP':return 'image/webp',data
    return None

def serve(dbpath,port):
    token=secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def send(self,code,mime,data,extra=None):
            if isinstance(data,str):data=data.encode('utf8')
            self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.send_header('X-Content-Type-Options','nosniff');self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'none'; img-src 'self'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            for k,v in (extra or {}).items():self.send_header(k,v)
            try:self.end_headers();self.wfile.write(data)
            except (BrokenPipeError,ConnectionResetError):pass  # browser navigated away
        def check(self):
            host=self.headers.get('Host',''); expected=f'127.0.0.1:{self.server.server_port}'
            if host!=expected: self.send(403,'text/plain','Open the exact local URL printed in the terminal.');return False
            return True
        def err(self,msg):self.send(400,'text/html; charset=utf-8',layout('Cannot complete action',head('Catalog','Cannot complete action')+'<p class="note error">'+esc(msg)+'</p><p>Use Back to review your entry, or '+link('/','reopen the catalog')+'.</p>'))
        def do_GET(self):
            if not self.check():return
            req=urlsplit(self.path);q={k:v[-1] for k,v in parse_qs(req.query).items()}
            try:
                with closing(c.connect(dbpath)) as db:
                    routes={'/':index,'/asset':asset,'/projects':projects,'/sources':sources,'/retire':confirm_retire,'/project':sheet,'/edition':edition_view}
                    if req.path in routes:self.send(200,'text/html; charset=utf-8',routes[req.path](db,token,q))
                    elif req.path=='/style.css':self.send(200,'text/css',Path(__file__).with_name('style.css').read_bytes())
                    elif req.path=='/preview':
                        result=preview(db,q['id'])
                        if result:self.send(200,*result)
                        else:self.send(404,'text/plain','Preview unavailable. The file may have moved or changed.')
                    elif req.path=='/export':
                        p=int(q['project']);m=json.loads(c.edition(db,p,int(q['edition']))['body']) if 'edition' in q else c.manifest(db,p); fmt=q.get('fmt')
                        if fmt not in ('json','csv','txt'):raise c.Problem('Unknown format.')
                        data={'csv':c.csv_export,'json':lambda v:json.dumps(v,ensure_ascii=False,indent=2),'txt':c.credits}[fmt](m)
                        self.send(200,{'csv':'text/csv','json':'application/json','txt':'text/plain'}[fmt]+'; charset=utf-8',data,{'Content-Disposition':f'attachment; filename="creditloom-{p}.{fmt}"'})
                    else:self.send(404,'text/plain','Not found.')
            except (c.Problem,KeyError,ValueError) as e:self.err(str(e))
            except sqlite3.OperationalError:self.err('Catalog unavailable or busy; try again.')
        def do_POST(self):
            if not self.check():return
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=32768 or self.headers.get_content_type()!='application/x-www-form-urlencoded':raise c.Problem('Unsupported form.')
                fields={k:v[-1] for k,v in parse_qs(self.rfile.read(n).decode('utf8'),keep_blank_values=True,max_num_fields=32).items()}
                if not secrets.compare_digest(fields.pop('token','').encode(),token.encode()):self.send(403,'text/plain','Reopen this page after restarting Creditloom.');return
                with closing(c.connect(dbpath)) as db:
                    if self.path=='/new': dest=project_url(c.new_project(db,fields['name']))
                    elif self.path=='/scan':
                        f=Path(c.clean(fields['folder'],'Folder path',4096)).expanduser()
                        if not f.is_absolute() or f.resolve() in (Path(f.anchor),Path.home().resolve()):raise c.Problem('Choose a specific absolute media folder, not a drive root or entire home.')
                        c.scan(db,f,fields['name']);dest='/sources'
                    elif self.path=='/retire':
                        r=db.execute('SELECT name FROM roots WHERE id=?',(int(fields['id']),)).fetchone()
                        if not r:raise c.Problem('Source not found.')
                        c.retire(db,r['name'],fields['folder']);dest='/sources'
                    elif self.path=='/rescan':
                        r=db.execute('SELECT name,folder FROM roots WHERE id=?',(int(fields['id']),)).fetchone()
                        if not r:raise c.Problem('Source not found.')
                        c.scan(db,r['folder'],r['name']);dest='/sources'
                    elif self.path=='/annotate':k=fields['id'];c.annotate(db,k,fields['rev'],fields);dest=asset_url(k)
                    elif self.path=='/place':p=int(fields['project']);c.add_use(db,p,fields['asset'],fields['placement']);dest=project_url(p)
                    elif self.path=='/unplace':p=int(fields['project']);c.remove_use(db,p,int(fields['uid']));dest=project_url(p)
                    elif self.path=='/freeze':p=int(fields['project']);eid=c.freeze(db,p,fields['label']);dest=url('/edition',project=p,id=eid)
                    else:self.send(404,'text/plain','Not found.');return
                self.send(303,'text/plain','Saved.',{'Location':dest})
            except (c.Problem,KeyError,ValueError,sqlite3.OperationalError,OSError) as e:self.err(e)
    return ThreadingHTTPServer(('127.0.0.1',port),Handler)

