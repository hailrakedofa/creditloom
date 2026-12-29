import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from creditloom import catalog as c
from creditloom.checkfiles import portable_leaf

class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.p=Path(self.tmp.name);self.d=self.p/'source';self.d.mkdir()
        self.db=c.connect(self.p/'db');self.addCleanup(self.db.close)
        (self.d/'photo.png').write_bytes(b'alpha');self.k=hashlib.sha256(b'alpha').hexdigest()
    def scan(self):return c.scan(self.db,self.d,'Photos')
    def setup_project(self):
        self.scan();p=c.new_project(self.db,'Launch');self.fields=dict(title='Plate',source='Origin',terms='Written note',credit='Artist',creator='A',tags='summer')
        c.annotate(self.db,self.k,0,self.fields);c.add_use(self.db,p,self.k,'Cover');return p
    def test_scan_readonly(self):
        stat=(self.d/'photo.png').stat();self.assertEqual(self.scan()['new_assets'],1);self.assertEqual(self.scan()['new_assets'],0);self.assertEqual((self.d/'photo.png').stat().st_mtime_ns,stat.st_mtime_ns)
    def test_copies_rename_rebind(self):
        self.scan();(self.d/'copy.PNG').write_bytes(b'alpha');self.scan();self.assertEqual(c.search(self.db,status='copies')[1],1)
        (self.d/'photo.png').rename(self.d/'fish.png');self.scan();self.assertEqual(sum(x['present'] for x in c.places(self.db,self.k)),2)
        dest=self.p/'moved';self.d.rename(dest)
        with self.assertRaises(c.Problem):c.scan(self.db,dest,'Photos')
        c.scan(self.db,dest,'Photos',True);self.assertEqual(c.search(self.db)[1],1)
    def test_same_filename_replaced_no_credit_bleed(self):
        p=self.setup_project();(self.d/'photo.png').write_bytes(b'new');self.scan()
        self.assertEqual(c.search(self.db,status='missing')[1],1);m=c.manifest(self.db,p);self.assertEqual(m['placements'][0]['issues'],['offline']);new=hashlib.sha256(b'new').hexdigest();self.assertEqual(c.record(self.db,new)['credit'],'')
    def test_scan_rollback(self):
        self.scan();(self.d/'a.png').write_bytes(b'bee')
        original=c.digest
        def fail(p):
            if p.name=='photo.png':raise OSError('simulated read failure')
            return original(p)
        with patch.object(c,'digest',fail),self.assertRaises(OSError):self.scan()
        self.assertEqual(c.search(self.db)[1],1);self.assertEqual(c.places(self.db,self.k)[0]['present'],1)
    def test_missing_root_keeps_status(self):
        self.scan();self.d.rename(self.p/'gone')
        with self.assertRaises(FileNotFoundError):self.scan()
        self.assertEqual(c.places(self.db,self.k)[0]['present'],1)
    def test_ignores_hidden_unsupported_and_links(self):
        (self.d/'.tmp.png').write_bytes(b'1');(self.d/'app.exe').write_bytes(b'2');(self.d/'.cache').mkdir();(self.d/'.cache'/'f.png').write_bytes(b'3')
        if os.name!='nt':(self.d/'alias.png').symlink_to(self.d/'photo.png')
        self.assertEqual(self.scan()['files'],1)
    def test_scan_name_validation(self):
        self.scan()
        with self.assertRaises(c.Problem):c.scan(self.db,self.d,'Second')
        with self.assertRaises(c.Problem):c.scan(self.db,self.d,' ')
    def test_search_literal_conjunctive_and_escaped(self):
        p=self.setup_project();c.annotate(self.db,self.k,1,{**self.fields,'title':'Wind 75%_print!','creator':'Kiran'})
        self.assertEqual(c.search(self.db,'Kiran 75%_ Photos')[1],1);self.assertEqual(c.search(self.db,q='%_absent')[1],0);self.assertEqual(c.search(self.db,kind='Audio')[1],0)
    def test_pagination(self):
        for i in range(110):(self.d/f'original-{i:03}.png').write_text(str(i))
        self.scan();pages=[c.search(self.db,page=i)[0] for i in (1,2,3)];self.assertEqual([len(x) for x in pages],[45,45,21]);self.assertEqual(len({a['id'] for pg in pages for a in pg}),111);self.assertEqual(c.search(self.db,page=800)[2],3)
    def test_stale_edit(self):
        self.setup_project()
        with self.assertRaises(c.Problem):c.annotate(self.db,self.k,0,{**self.fields,'title':'Clobber'})
        self.assertEqual(c.record(self.db,self.k)['title'],'Plate')
    def test_blank_validation(self):
        self.setup_project()
        with self.assertRaises(c.Problem):c.annotate(self.db,self.k,1,{'title':' '})
        with self.assertRaises(c.Problem):c.new_project(self.db,'launch')
    def test_duplicate_placement_and_cross_project_delete(self):
        p=self.setup_project();uid=self.db.execute('SELECT id FROM uses').fetchone()[0];p2=c.new_project(self.db,'second')
        with self.assertRaises(c.Problem):c.add_use(self.db,p,self.k,'Cover')
        with self.assertRaises(c.Problem):c.remove_use(self.db,p2,uid)
        self.assertEqual(len(c.manifest(self.db,p)['placements']),1)
    def test_edition_immutable_when_credits_change(self):
        p=self.setup_project();eid=c.freeze(self.db,p,'1st');e=c.edition(self.db,p,eid);m=json.loads(e['body']);c.annotate(self.db,self.k,1,{**self.fields,'title':'Renamed'})
        self.assertEqual(json.loads(c.edition(self.db,p,eid)['body']),m);self.assertEqual(c.changes(m,c.manifest(self.db,p)),[('Changed','Cover','title')])
    def test_freeze_attests_actual_bytes(self):
        p=self.setup_project();(self.d/'photo.png').write_bytes(b'beta!')
        with self.assertRaisesRegex(c.Problem,'changed since'):c.freeze(self.db,p,'Invalid')
        self.assertEqual(self.db.execute('SELECT count(*) FROM editions').fetchone()[0],0)
    def test_freeze_checks_alternate_copy(self):
        p=self.setup_project();(self.d/'other.jpg').write_bytes(b'alpha');self.scan();(self.d/'photo.png').unlink()
        self.assertEqual(c.freeze(self.db,p,'Valid'),1)
    def test_empty_or_incomplete_cannot_freeze(self):
        p=c.new_project(self.db,'Test');self.scan()
        with self.assertRaises(c.Problem):c.freeze(self.db,p,'empty')
        c.add_use(self.db,p,self.k,'Cover')
        self.assertEqual(set(c.manifest(self.db,p)['placements'][0]['issues']),{'source','terms','credit'})
        with self.assertRaises(c.Problem):c.freeze(self.db,p,'unfinished')
    def test_stable_placement_ids(self):
        p=self.setup_project();m=c.manifest(self.db,p);c.remove_use(self.db,p,m['placements'][0]['uid']);c.add_use(self.db,p,self.k,'Poster');ch=c.changes(m,c.manifest(self.db,p));self.assertEqual([r[0] for r in ch],['Removed','Added'])
    def test_export_dedupes_credits_not_placements(self):
        p=self.setup_project();c.add_use(self.db,p,self.k,'Page 2');m=c.manifest(self.db,p);self.assertEqual(len(m['placements']),2);self.assertEqual(c.credits(m).count('Plate — Artist'),1)
    def test_export_no_absolute_paths(self):
        p=self.setup_project();m=c.manifest(self.db,p);self.assertNotIn(str(self.d),json.dumps(m));self.assertNotIn(str(self.d),c.csv_export(m))
    def test_csv_escaped_and_neutralized(self):
        p=self.setup_project();c.annotate(self.db,self.k,1,{**self.fields,'title':'=2+2','credit':'A, "B"'});csv=c.csv_export(c.manifest(self.db,p));self.assertIn("'=2+2",csv);self.assertIn('"A, ""B"""',csv)
    def test_guard_unknown_db(self):
        other=self.p/'other';d=sqlite3.connect(other);d.execute('CREATE TABLE mine(a)');d.close()
        with self.assertRaises(c.Problem):c.connect(other)
    def test_paths(self):
        self.assertIsNone(portable_leaf(self.d,'../photo.png'));self.assertIsNone(portable_leaf(self.d,str(self.d/'photo.png')));self.assertEqual(portable_leaf(self.d,'photo.png'),self.d/'photo.png')

if __name__=='__main__':unittest.main()
