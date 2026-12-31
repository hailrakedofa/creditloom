"""Optional actual Chromium review: python tests/browser_acceptance.py --browser /path/to/chrome --out /tmp/creditloom-qa"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from creditloom.catalog import connect
from creditloom.demo import seed
from creditloom.web import serve

def check(condition,msg):
    if not condition:raise AssertionError(msg)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--browser');ap.add_argument('--out',required=True,type=Path);args=ap.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    geometry=0
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);dbpath=d/'studio.sqlite';db=connect(dbpath);seed(db,d/'plates');db.close()
        server=serve(dbpath,0);threading.Thread(target=server.serve_forever,daemon=True).start()
        base='http://127.0.0.1:'+str(server.server_port)
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(executable_path=args.browser,headless=True)
                ctx=browser.new_context(viewport={'width':1280,'height':900},device_scale_factor=1)
                page=ctx.new_page();errs=[];page.on('pageerror',lambda e:errs.append(str(e)))
                page.goto(base+'/');page.get_by_role('heading',name='Asset index').wait_for()
                check(page.get_by_text('7 matched').is_visible(),'Initial index')
                check(page.locator('img').evaluate_all('(e)=>e.every(i=>i.complete && i.naturalWidth>0)'),'Original thumbnails')
                page.screenshot(path=str(args.out/'index-desktop.png'))
                # Compare a gallery-first alternative against the actual metadata-led workbench.
                # Presentation-only review, not a shipped alternate mode.
                gallery=ctx.new_page();gallery.goto(base+'/')
                gallery.evaluate("""() => {let grid=document.querySelector('section'); grid.querySelector('.strip').remove();grid.style.cssText='display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;align-content:start;margin-top:20px';for(let row of grid.querySelectorAll('.row')){row.style.cssText='display:flex;flex-direction:column;align-items:stretch;gap:4px;border:0';let thumb=row.querySelector('.thumb');thumb.style.cssText='display:block;width:100%;height:112px;object-fit:cover';row.querySelector('.by').remove();row.querySelector('.status').remove()}}""")
                gallery.screenshot(path=str(args.out/'design-alternative.png'));gallery.close()
                page.keyboard.press('Tab');check(page.evaluate("document.activeElement.textContent==='Skip to workspace'"),'Keyboard skip link');page.keyboard.press('Enter');check(page.url.endswith('#main'),'Skip to content')
                page.get_by_label('Find title, creator, tag or path').fill('signal mast');page.get_by_role('button',name='Find').click();check(page.get_by_text('1 matched').is_visible(),'Search narrows index')
                page.get_by_role('link',name='Clear',exact=True).click();check(page.get_by_text('7 matched').is_visible(),'Clear restores all')
                page.get_by_label('Show',exact=True).select_option('uncredited');page.get_by_role('button',name='Find').click()
                page.get_by_role('link',name='Low water',exact=True).click();info=page.url;check(page.get_by_label('Publishable credit line').input_value()=='','Credit gap')
                page.get_by_label('Publishable credit line').fill('Coastline working group');page.get_by_role('button',name='Save credit record').click();check(page.get_by_label('Publishable credit line').input_value()=='Coastline working group','Saved credit')
                page.get_by_role('link',name='Coastline / field guide',exact=True).click();pr=page.url
                page.get_by_label('Edition label').fill('Print proof');page.get_by_role('button',name='Lock edition').click();ed=page.url
                check(page.get_by_text('No changes since this edition.').is_visible(),'Frozen edition');page.screenshot(path=str(args.out/'edition-desktop.png'))
                with page.expect_download() as dl:page.get_by_role('link',name='Manifest',exact=True).click()
                saved=json.loads(Path(dl.value.path()).read_text());check(len(saved['placements'])==3,'Download handoff')
                page.goto(info);second=ctx.new_page();second.goto(info);second.get_by_label('Title',exact=True).fill('Corrected tide plate');second.get_by_role('button',name='Save credit record').click()
                page.get_by_label('Title',exact=True).fill('Stale tab');page.get_by_role('button',name='Save credit record').click()
                check(page.get_by_text('This asset changed in another tab',exact=False).is_visible(),'Stale tab not accepted');second.close()
                page.goto(ed);check(page.get_by_text('Changed · Page 08 / opening figure · title').is_visible(),'Edition diff')
                page.goto(base+'/sources');(d/'extra').mkdir();(d/'extra'/'script.txt').write_text('Original demo script')
                page.get_by_label('Collection name').fill('Scripts');page.get_by_label('Absolute folder path').fill(str(d/'extra'));page.get_by_role('button',name='Index folder').click()
                check(page.get_by_text('Scripts',exact=True).is_visible(),'New folder indexed through UI')
                child=d/'extra'/'nested';child.mkdir();(child/'note.txt').write_text('A newly created original')
                page.get_by_label('Collection name').fill('Nested');page.get_by_label('Absolute folder path').fill(str(child));page.get_by_role('button',name='Index folder').click()
                check(page.get_by_text('Source folder overlaps Scripts',exact=False).is_visible(),'Overlapping folder rejected in actual UI')
                page.get_by_role('link',name='Sources',exact=True).click()
                row=page.locator('.ledger',has=page.get_by_text('Scripts',exact=True));row.get_by_role('link',name='Retire collection').click()
                page.get_by_role('link',name='Cancel and return to sources').click()
                row=page.locator('.ledger',has=page.get_by_text('Scripts',exact=True));row.get_by_role('link',name='Retire collection').click()
                page.get_by_role('button',name='Retire collection, keep records').click()
                check(page.get_by_text('Scripts (retired)',exact=True).is_visible(),'Retirement shown')
                check((d/'extra'/'script.txt').read_text()=='Original demo script','Original never modified')
                row=page.locator('.ledger',has=page.get_by_text('Scripts (retired)',exact=True));row.get_by_role('button',name='Resume indexing').click()
                check(page.get_by_text('Scripts',exact=True).is_visible(),'Source resumed')
                check(child.joinpath('note.txt').read_text()=='A newly created original','Nested original intact')
                # New file is in the reopened parent source, only once.
                page.screenshot(path=str(args.out/'sources-desktop.png'))
                page.get_by_role('link',name='Asset index',exact=True).click();check(page.get_by_text('9 matched').is_visible(),'New assets visible without duplicated root')
                page.get_by_role('link',name='script',exact=True).click();page.get_by_label('Placement (for example Page 06 / figure 2)').fill('Appendix / insert');page.get_by_role('button',name='Add placement').click()
                check(page.get_by_text('Appendix / insert',exact=True).is_visible(),'Placement added')
                page.locator('.ledger',has=page.get_by_text('Appendix / insert',exact=True)).get_by_role('button').click();check(page.get_by_text('Appendix / insert',exact=True).count()==0,'Placement removed')
                # Repeat every main view, including long inputs, at mobile and desktop widths.
                page.goto(info);page.get_by_label('Title',exact=True).fill('X'*230);page.get_by_role('button',name='Save credit record').click()
                for width in (360,390,768,1024,1440):
                    page.set_viewport_size({'width':width,'height':850})
                    for path in (base+'/',base+'/sources',base+'/projects',pr,info,ed,base+'/?q=absent',base+'/?page=bad'):
                        page.goto(path)
                        ok=page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
                        check(ok,f'Horizontal overflow: {path} at {width}');geometry+=1
                    if width==390:page.goto(pr);page.screenshot(path=str(args.out/'sheet-mobile.png'),full_page=True)
                check(not errs,'Unexpected JS errors: '+str(errs));browser.close()
        finally:server.shutdown();server.server_close()
    print(f'PASS: browser workflow and {geometry} reflow assertions; screenshots in {args.out}')
if __name__=='__main__':main()

