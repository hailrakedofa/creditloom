"""python -m creditloom --help"""
import argparse
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from . import __version__, catalog as c
from .demo import seed

def default_path():
    if os.name=='nt':root=Path(os.environ.get('LOCALAPPDATA',Path.home()))
    elif sys.platform=='darwin':root=Path.home()/'Library'/'Application Support'
    else:root=Path(os.environ.get('XDG_DATA_HOME',Path.home()/'.local'/'share'))
    return root/'Creditloom'/'catalog.sqlite3'

def run(argv=None):
    ap=argparse.ArgumentParser(prog='creditloom',description='Index original media and track its credits across productions.')
    ap.add_argument('--version',action='version',version=__version__)
    ap.add_argument('--db',type=Path,default=default_path(),help='Catalog path (default: user data directory)')
    commands=ap.add_subparsers(dest='action',required=True)
    s=commands.add_parser('scan',help='Index or refresh an explicit source folder');s.add_argument('folder');s.add_argument('--name',required=True);s.add_argument('--rebind',action='store_true',help='Explicitly relocate this named collection to a new folder')
    s=commands.add_parser('retire',help='Stop indexing a collection, keep notes, editions and original files');s.add_argument('name')
    s=commands.add_parser('serve',help='Start the local browser workbench');s.add_argument('--port',type=int,default=0);s.add_argument('--open',action='store_true')
    s=commands.add_parser('demo',help='Populate a fresh catalog with original examples');s.add_argument('folder')
    s=commands.add_parser('search',help='Search and filter indexed assets');s.add_argument('query',nargs='?',default='');s.add_argument('--kind',default='');s.add_argument('--status',choices=('missing','copies','uncredited',''),default='');s.add_argument('--page',type=int,default=1)
    s=commands.add_parser('export',help='Print a current or locked project cue sheet');s.add_argument('project',type=int);s.add_argument('--edition',type=int);s.add_argument('--format',choices=('json','csv','txt'),default='json')
    s=commands.add_parser('backup',help='Create a consistent SQLite snapshot without overwriting');s.add_argument('destination',type=Path)
    commands.add_parser('list',help='List folder names, paths and projects')
    a=ap.parse_args(argv); path=a.db.expanduser().resolve();path.parent.mkdir(parents=True,exist_ok=True)
    try:
        with closing(c.connect(path)) as db:
            if a.action=='scan':print(json.dumps(c.scan(db,a.folder,a.name,a.rebind)))
            elif a.action=='retire':c.retire(db,a.name);print('Collection retired; originals unchanged.')
            elif a.action=='demo':print('Created demo project',seed(db,a.folder))
            elif a.action=='search':
                rows,total,page=c.search(db,a.query,a.kind,a.status,a.page);print(json.dumps(dict(total=total,page=page,assets=rows),ensure_ascii=False))
            elif a.action=='list':
                print(json.dumps({k:[dict(r) for r in db.execute('SELECT * FROM '+k+' ORDER BY id')] for k in ('roots','projects')},ensure_ascii=False,indent=2))
            elif a.action=='export':
                m=json.loads(c.edition(db,a.project,a.edition)['body']) if a.edition else c.manifest(db,a.project)
                sys.stdout.write({'json':lambda m:json.dumps(m,ensure_ascii=False,indent=2)+'\n','csv':c.csv_export,'txt':c.credits}[a.format](m))
            elif a.action=='backup':
                dest=a.destination.expanduser().resolve()
                with dest.open('xb'):pass
                try:
                    with closing(sqlite3.connect(dest)) as other:db.backup(other)
                except BaseException:
                    dest.unlink(missing_ok=True);raise
                print('Saved catalog snapshot to',dest)
        if a.action=='serve':
            from .web import serve
            with serve(path,a.port) as server:
                address=f'http://127.0.0.1:{server.server_port}/'
                print('Creditloom:',address,flush=True)
                if a.open:
                    import webbrowser
                    webbrowser.open(address)
                try:server.serve_forever()
                except KeyboardInterrupt:pass
    except (ValueError,OSError,sqlite3.Error) as e:print('Creditloom:',e,file=sys.stderr);return 2
    return 0

if __name__=='__main__':raise SystemExit(run())
