"""Regression tests for root identity, version migration and independent SQLite writers."""
from pathlib import Path
import hashlib
import json
import os
import sqlite3
from contextlib import closing
import tempfile
import threading
import unittest
from unittest.mock import patch
from creditloom import catalog as c

class SourceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.parent=self.base/'media';self.parent.mkdir()
        self.child=self.parent/'nest';self.child.mkdir();self.sibling=self.base/'media-other';self.sibling.mkdir()
        self.file=self.child/'sample.txt';self.file.write_bytes(b'example original')
        self.key=hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.path=self.base/'catalog.db'
        self.db=c.connect(self.path);self.addCleanup(self.db.close)

    def state(self,db=None):
        db=db or self.db
        return tuple(tuple(tuple(r) for r in db.execute('SELECT * FROM '+table+' ORDER BY rowid')) for table in ('roots','assets','locations','projects','uses','editions'))

    def test_parent_then_child_and_prefix_sibling(self):
        c.scan(self.db,self.parent,'Parent')
        previous=self.state()
        with self.assertRaisesRegex(c.Problem,'overlaps Parent'):c.scan(self.db,self.child,'Child')
        self.assertEqual(previous,self.state())
        c.scan(self.db,self.sibling,'Sibling');self.assertEqual(c.search(self.db,status='copies')[1],0)

    def test_child_then_parent(self):
        c.scan(self.db,self.child,'Child');previous=self.state()
        with self.assertRaisesRegex(c.Problem,'overlaps Child'):c.scan(self.db,self.parent,'Parent')
        self.assertEqual(previous,self.state())

    def test_rebind_overlap_rollback(self):
        c.scan(self.db,self.child,'Child');c.scan(self.db,self.sibling,'Sibling');previous=self.state()
        with self.assertRaisesRegex(c.Problem,'overlaps Child'):c.scan(self.db,self.parent,'Sibling',True)
        self.assertEqual(previous,self.state())

    def test_retire_preserves_record_and_allows_separate_child(self):
        c.scan(self.db,self.parent,'Parent')
        c.annotate(self.db,self.key,0,dict(title='Study',credit='Artist',source='Original',terms='Own work'))
        p=c.new_project(self.db,'Guide');c.add_use(self.db,p,self.key,'One');eid=c.freeze(self.db,p,'Proof');old=c.edition(self.db,p,eid)
        c.retire(self.db,'parent');self.assertEqual(c.search(self.db,status='missing')[1],1);self.assertEqual(self.file.read_bytes(),b'example original')
        c.scan(self.db,self.child,'Child');self.assertEqual(c.search(self.db,status='missing')[1],0);self.assertEqual(c.manifest(self.db,p)['placements'][0]['copies'],1)
        self.assertEqual(c.edition(self.db,p,eid),old)
        with self.assertRaisesRegex(c.Problem,'overlaps Child'):c.scan(self.db,self.parent,'Parent')
        c.retire(self.db,'Child');c.scan(self.db,self.parent,'Parent');self.assertEqual(c.record(self.db,self.key)['credit'],'Artist')

    def test_stale_retire_confirmation_after_rebind(self):
        c.scan(self.db,self.parent,'Source')
        c.scan(self.db,self.sibling,'Source',True)
        prior=self.state()
        with self.assertRaisesRegex(c.Problem,'Source moved since'):c.retire(self.db,'Source',str(self.parent))
        self.assertEqual(self.state(),prior)

    def test_fresh_schema_race(self):
        gate=threading.Barrier(5);path=self.base/'race-created.db';results=[];errors=[]
        def connect_once():
            try:
                gate.wait(5);db=c.connect(path)
                results.append(db.execute('PRAGMA user_version').fetchone()[0]);db.close()
            except Exception as e:errors.append(str(e))
        threads=[threading.Thread(target=connect_once,daemon=True) for _ in range(5)]
        for t in threads:t.start()
        for t in threads:t.join(10)
        self.assertFalse(any(t.is_alive() for t in threads));self.assertEqual(errors,[]);self.assertEqual(results,[2]*5)

    def test_canonical_symlink_alias(self):
        if os.name=='nt':self.skipTest('Windows symlink permission varies')
        alias=self.base/'alias';alias.symlink_to(self.parent,target_is_directory=True);c.scan(self.db,alias,'Alias')
        with self.assertRaisesRegex(c.Problem,'overlaps Alias'):c.scan(self.db,self.child,'Child')
        with self.assertRaisesRegex(c.Problem,'Already indexed'):c.scan(self.db,self.parent,'Parent')
        self.assertEqual(c.search(self.db)[1],1)

    def test_same_bytes_different_path_are_copies(self):
        c.scan(self.db,self.parent,'Parent');(self.sibling/'copy.txt').write_bytes(self.file.read_bytes());c.scan(self.db,self.sibling,'Sibling')
        rows,total,_=c.search(self.db,status='copies');self.assertEqual(total,1);self.assertEqual(rows[0]['copies'],2)

    def test_legacy_v1_overlapping_roots_migrate_without_touching_notes_or_editions(self):
        legacy=self.base/'legacy.db'
        with closing(sqlite3.connect(legacy)) as db, db:
            db.executescript(c.SCHEMA.replace(', active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))','')+'PRAGMA user_version=1;')
            db.execute('INSERT INTO roots VALUES(?,?,?)',(1,'Parent',str(self.parent)));db.execute('INSERT INTO roots VALUES(?,?,?)',(2,'Child',str(self.child)))
            db.execute('INSERT INTO assets(id,title,kind,size,creator,credit,source,terms) VALUES(?,?,?,?,?,?,?,?)',(self.key,'Original','Document',self.file.stat().st_size,'Creator','Artist','Reference','Permission'))
            db.execute('INSERT INTO locations VALUES(1,?,?,1)',('nest/sample.txt',self.key));db.execute('INSERT INTO locations VALUES(2,?,?,1)',('sample.txt',self.key))
            db.execute("INSERT INTO projects VALUES(1,'Project')")
            db.execute("INSERT INTO uses VALUES(1,1,?,'Cover')",(self.key,))
            old={'format':'creditloom-project/v1','project':'Project','placements':[{'uid':1,'digest':self.key,'copies':2,'placement':'Cover','title':'Original'}]}
            db.execute('INSERT INTO editions VALUES(1,1,?,?,?)',('Old','2026-01-01',json.dumps(old)))
        db=c.connect(legacy);self.addCleanup(db.close)
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],2)
        self.assertEqual(c.legacy_overlaps(db),[('Child','Parent')]);self.assertEqual(c.search(db,status='copies')[1],0)
        self.assertEqual(c.manifest(db,1)['placements'][0]['copies'],1)
        self.assertEqual(c.record(db,self.key)['credit'],'Artist')
        self.assertEqual(json.loads(c.edition(db,1,1)['body']),old)
        with self.assertRaisesRegex(c.Problem,'overlapping sources'):c.freeze(db,1,'New')
        c.retire(db,'Child');c.scan(db,self.parent,'Parent')
        self.assertEqual(c.legacy_overlaps(db),[]);self.assertEqual(c.freeze(db,1,'New'),2)
        self.assertEqual(json.loads(c.edition(db,1,1)['body']),old)
        self.assertEqual(len(c.places(db,self.key)),2)

    def race(self,folderA,nameA,folderB,nameB,first_fault=False):
        # Real writes via two independently opened SQLite connections. Hold A
        # while hashing after its registration statement; B starts while A owns
        # the writer. On the original implementation B's SELECT could stage a
        # stale upsert before the first writer finished.
        (self.sibling/'second.txt').write_bytes(b'second data'); entered=threading.Event();attempt=threading.Event();release=threading.Event();finishedB=threading.Event()
        out={};original=c.digest
        def hashing(p):
            if threading.current_thread().name=='first-scan':
                entered.set()
                if not release.wait(10):raise AssertionError('test barrier timed out')
                if first_fault:raise OSError('synthetic read fault')
            return original(p)
        def run(label,folder,name):
            db=c.connect(self.path)
            if label=='B':db.set_trace_callback(lambda sql: attempt.set() if 'BEGIN IMMEDIATE' in sql or 'INSERT INTO roots' in sql else None)
            try:out[label]=('ok',c.scan(db,folder,name))
            except (c.Problem,OSError) as e:out[label]=('error',str(e))
            finally:
                db.close()
                if label=='B':finishedB.set()
        a=threading.Thread(target=run,args=('A',folderA,nameA),name='first-scan',daemon=True);b=threading.Thread(target=run,args=('B',folderB,nameB),name='second-scan',daemon=True)
        with patch.object(c,'digest',hashing):
            a.start()
            try:
                self.assertTrue(entered.wait(5),'A did not enter scan')
                b.start()
                self.assertTrue(attempt.wait(5),'B did not attempt its write')
                self.assertFalse(finishedB.wait(.1),'B unexpectedly finished before A')
            finally:
                release.set();a.join(11);b.join(11)
        self.assertFalse(a.is_alive());self.assertFalse(b.is_alive())
        return out

    def test_concurrent_same_name_different_paths(self):
        out=self.race(self.parent,'Collection',self.sibling,'COLLECTION')
        self.assertEqual(out['A'][0],'ok');self.assertEqual(out['B'][0],'error');self.assertIn('another folder',out['B'][1]);self.assertEqual(len(self.state()[0]),1)
        self.assertEqual(self.db.execute('SELECT folder FROM roots').fetchone()[0],str(self.parent))
        self.assertEqual(c.search(self.db)[1],1)

    def test_concurrent_overlapping_names(self):
        out=self.race(self.parent,'Parent',self.child,'Child')
        self.assertEqual(out['A'][0],'ok');self.assertEqual(out['B'][0],'error');self.assertIn('overlaps Parent',out['B'][1]);self.assertEqual(len(self.state()[0]),1)

    def test_concurrent_failed_writer_does_not_poison_registration(self):
        out=self.race(self.parent,'Collection',self.sibling,'COLLECTION',True)
        self.assertEqual(out['A'][0],'error');self.assertEqual(out['B'][0],'ok');self.assertEqual(self.db.execute('SELECT folder FROM roots').fetchone()[0],str(self.sibling))
        self.assertEqual(c.search(self.db)[1],1)

if __name__=='__main__':unittest.main()

