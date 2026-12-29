import json
from pathlib import Path
import re
import sqlite3
from contextlib import closing
import subprocess
import sys
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request,urlopen

class Entrypoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(); cls.addClassCleanup(cls.tmp.cleanup)
        cls.dir=Path(cls.tmp.name);cls.db=cls.dir/'studio.db';cls.source=cls.dir/'plates'
        cls.command('demo',str(cls.source));args=[sys.executable,'-m','creditloom','--db',str(cls.db),'serve']
        cls.proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        cls.addClassCleanup(cls.stop);cls.base=cls.proc.stdout.readline().split()[-1].rstrip('/')
    @classmethod
    def stop(cls):cls.proc.terminate();cls.proc.communicate(timeout=5)
    @classmethod
    def command(cls,*args):
        return subprocess.run([sys.executable,'-m','creditloom','--db',str(cls.db),*args],capture_output=True,text=True,check=True).stdout
    def get(self,path):return urlopen(self.base+path,timeout=3).read().decode()
    def test_search_clear_and_paginate(self):
        self.assertIn('7 matched',self.get('/'));self.assertIn('1 matched',self.get('/?q=soundings'));self.assertIn('No matches.',self.get('/?q=not-a-record'));self.assertIn('7 matched',self.get('/'))
        self.assertEqual(json.loads(self.command('search','soundings'))['total'],1)
    def test_credits_web_and_cli_match(self):
        self.assertEqual(self.get('/export?project=1&fmt=txt'),self.command('export','1','--format','txt'))
        self.assertEqual(json.loads(self.get('/export?project=1&fmt=json')),json.loads(self.command('export','1')))
    def test_no_token_no_mutation(self):
        with self.assertRaises(HTTPError) as e:urlopen(self.base+'/new',data=b'name=NotAllowed',timeout=3)
        self.assertEqual(e.exception.code,403);self.assertNotIn('NotAllowed',self.get('/projects'))
    def test_bad_host(self):
        with self.assertRaises(HTTPError) as e:urlopen(Request(self.base+'/',headers={'Host':'other.invalid'}))
        self.assertEqual(e.exception.code,403)
    def test_bad_values(self):
        with self.assertRaises(HTTPError) as e:self.get('/?page=NaN')
        self.assertEqual(e.exception.code,400)
    def test_backup_independent_and_no_overwrite(self):
        dest=self.dir/'backup.db';self.command('backup',str(dest))
        with closing(sqlite3.connect(dest)) as d:self.assertEqual(d.execute('SELECT count(*) FROM assets').fetchone()[0],7)
        with self.assertRaises(subprocess.CalledProcessError):self.command('backup',str(dest))
    def test_real_workflow(self):
        digest=json.loads(self.command('search','low water'))['assets'][0]['id'];page=self.get('/asset?id='+digest)
        token=re.search('name="token" value="([^"]+)"',page)[1]
        def post(endpoint,**fields):
            return urlopen(self.base+endpoint,data=urlencode(dict(token=token,**fields)).encode()).read().decode()
        page=post('/annotate',id=digest,rev='1',title='Low water',creator='Studio',tags='print',source='Original plate',terms='Demo permission',credit='Demo studio')
        self.assertIn('Demo studio',page)
        edition=post('/freeze',project='1',label='Printer v1');self.assertIn('No changes since this edition.',edition)
        snap=self.get('/export?project=1&edition=1&fmt=txt');self.assertIn('Demo studio',snap)
        post('/annotate',id=digest,rev='2',title='Low water',creator='Studio',tags='print',source='Original plate',terms='Demo permission',credit='Studio Two')
        self.assertIn('Changed · Page 08',self.get('/edition?project=1&id=1'));self.assertEqual(snap,self.get('/export?project=1&edition=1&fmt=txt'))
        self.assertIn('Studio Two',self.get('/export?project=1&fmt=txt'))

if __name__=='__main__':unittest.main()
