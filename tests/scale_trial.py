"""Deterministic filesystem oracle: python tests/scale_trial.py"""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
from time import perf_counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from creditloom import catalog as c

with TemporaryDirectory() as tmp:
    base=Path(tmp);folder=base/'originals';folder.mkdir()
    def payload(i):return ('test-original-'+str(i)).encode()
    def key(i):return sha256(payload(i)).hexdigest()
    for i in range(1500):(folder/f'plate-{i:04}.txt').write_bytes(payload(i))
    for i in range(300):(folder/f'copy-{i:04}.txt').write_bytes(payload(i))
    with closing(c.connect(base/'catalog.db')) as db:
        t=perf_counter();r=c.scan(db,folder,'Stress');duration=perf_counter()-t
        assert r==dict(files=1800,new_assets=1500,missing_locations=0)
        assert c.search(db,status='copies')[1]==300
        for i in range(150): (folder/f'plate-{i:04}.txt').rename(folder/f'renamed-{i:04}.txt')
        for i in range(300,390):(folder/f'plate-{i:04}.txt').unlink()
        for i in range(400,425):(folder/f'plate-{i:04}.txt').write_bytes(payload(10000+i))
        r=c.scan(db,folder,'Stress')
        assert r==dict(files=1710,new_assets=25,missing_locations=240),r
        expected={key(i) for i in [*range(300,390),*range(400,425)]}
        actual=set()
        for pg in range(1,4):
            rows,total,_=c.search(db,status='missing',page=pg)
            assert total==115
            actual.update(x['id'] for x in rows)
        assert actual==expected
        assert c.search(db,status='copies')[1]==300
        print(f'PASS: 1,800 input paths / 1,500 originals, 150 moves, 90 removals, 25 replacements; all 115 unavailable asset IDs exact. Initial scan {duration:.2f}s (tiny test files only).')
