"""Original small geometric studies, generated entirely with the standard library."""
from pathlib import Path
import math
import struct
import zlib
from .catalog import scan, annotate, new_project, add_use

def plate(path, variant, w=240, h=150):
    colors=[(217,120,68),(211,182,88),(114,153,151),(165,168,110),(186,149,179),(145,154,185)]
    c=colors[variant%6]; raw=bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            a=x/w; b=y/h
            angle=(a*1.7+b*1.1+variant*.09)*math.pi
            if variant%3==0: flag=abs((b+.19*math.sin(angle*3))*8%1-.5)<.13
            elif variant%3==1:flag=((a+.27*b)*6)%1<.16 and b>.22 or (a-.64)**2+(b-.33)**2<.032
            else:flag=(b>.58-.22*math.sin(4*a+variant))^(b>.72-.28*math.sin(6*a+variant))
            color=(36,43,43) if flag else c
            grain=((x*13+y*7+variant*11)%11)-5
            raw.extend(max(0,min(255,i+grain)) for i in color)
    def ck(t,data):return struct.pack('>I',len(data))+t+data+struct.pack('>I',zlib.crc32(t+data)&0xffffffff)
    path.write_bytes(b'\x89PNG\r\n\x1a\n'+ck(b'IHDR',struct.pack('>2I5B',w,h,8,2,0,0,0))+ck(b'IDAT',zlib.compress(bytes(raw),9))+ck(b'IEND',b''))

def seed(db,folder):
    folder=Path(folder); folder.mkdir(parents=True,exist_ok=True)
    if any(folder.iterdir()) or db.execute('SELECT 1 FROM roots UNION SELECT 1 FROM projects LIMIT 1').fetchone():raise ValueError('Demo needs an empty collection folder and catalog.')
    names=['Soundings','Signal mast','Low water','Headland','Breakwater','Outer reach']
    for i,n in enumerate(names):plate(folder/(n+'.png'),i)
    (folder/'field-notes.txt').write_text('Fictional sample production notes. All plates are original geometric studies.\n',encoding='utf-8')
    scan(db,folder,'Coastline plates');p=new_project(db,'Coastline / field guide')
    for a in db.execute('SELECT id,title FROM assets ORDER BY title').fetchall():
        k=a['id']; n=a['title'];annotate(db,k,0,dict(title=n,creator='Creditloom studio',source='Original study / Coastline series',terms='MIT (bundled sample)',credit='' if n=='Low water' else 'Creditloom studio',tags='coastline, type study' if n=='field-notes' else 'coastline, print, plate'))
        if n in ('Signal mast','Low water','Headland'):add_use(db,p,k,{'Signal mast':'Cover / front','Low water':'Page 08 / opening figure','Headland':'Page 12 / detail'}[n])
    return p
