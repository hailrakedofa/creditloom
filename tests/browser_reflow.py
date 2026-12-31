"""Browser regression for narrow source ledgers, retirement, and working cue sheets.

Run: python tests/browser_reflow.py --browser /path/to/chromium
Optional: --out DIRECTORY writes screenshots of synthetic records only.
"""
import argparse
import contextlib
from pathlib import Path
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
FOLDER = "2026_12_29_CoastlineGuide_MasterCreditsAndProductionStills_Share_ApprovedByEditorial_Archive"
COLLECTION = "CoastlineGuide_ArchiveFolder_MasterCreditsCollection_OriginalStillsAndCreditSheets"
PLACEMENT = "CoastlineGuide_ProductionEdit03_PrintRun02_CoverArtwork_MasterPlacementOpeningSequence"
CREDIT = "EditorialStudio_CoastlineProject_CoverArtworkPhotography_SourceArchive_CreditReference"
WIDTHS = (320, 390, 430, 431, 768, 790, 791, 1280)


def require(value, message):
    if not value:
        raise AssertionError(message)


def check_width(page, width):
    measured = page.evaluate("document.documentElement.scrollWidth")
    require(measured == width, f"{page.url}: expected {width}px, got {measured}px")


def check_text(locator, value):
    """Check the entire actual text fits its cell, even if a future CSS rule hides overflow."""
    require(locator.inner_text() == value, f"Text changed: {value}")
    result = locator.evaluate("""el => {
        const box = el.getBoundingClientRect();
        const range = document.createRange();
        range.selectNodeContents(el);
        const lines = Array.from(range.getClientRects()).filter(r => r.width && r.height);
        const inside = (r, b) => r.left >= b.left - 1 && r.right <= b.right + 1
            && r.top >= b.top - 1 && r.bottom <= b.bottom + 1;
        return lines.length > 0 && lines.every(r => inside(r, box)
            && r.left >= -1 && r.right <= document.documentElement.clientWidth + 1);
    }""")
    require(result, f"Text extends beyond its visible box: {value}")


def tab_to(page, control):
    """Use the keyboard, checking the entire horizontal focus indicator fits the viewport."""
    for _ in range(40):
        page.keyboard.press("Tab")
        if control.evaluate("el => el === document.activeElement"):
            require(control.evaluate("""el => {
                const css = getComputedStyle(el), r = el.getBoundingClientRect();
                const edge = parseFloat(css.outlineWidth) + parseFloat(css.outlineOffset);
                return el.matches(':focus-visible') && css.outlineStyle !== 'none'
                    && edge > 0 && r.left >= edge - 1
                    && r.right + edge <= document.documentElement.clientWidth + 1;
            }"""), f"Focus ring missing or clipped on {control.inner_text()}")
            return
    raise AssertionError(f"Unreachable by keyboard: {control.inner_text()}")


@contextlib.contextmanager
def server(db):
    cmd = [sys.executable, "-m", "creditloom", "--db", str(db), "serve"]
    with subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, text=True) as proc:
        try:
            line = proc.stdout.readline().strip()
            require(line.startswith("Creditloom: http://127.0.0.1:"), f"Server did not start: {line}")
            yield line.split()[-1]
        finally:
            proc.terminate()
            proc.wait(timeout=5)


def run(page, base, source, out):
    if out:
        out.mkdir(parents=True, exist_ok=True)

    def shot(name):
        if out:
            page.screenshot(path=str(out / f"{name}.png"), full_page=True)

    def link(name):
        return page.get_by_role("link", name=name, exact=True)

    page.goto(base)
    link("Sources").click()
    page.get_by_label("Collection name").fill(COLLECTION)
    page.get_by_label("Absolute folder path").fill(str(source))
    page.get_by_role("button", name="Index folder").click()
    link("Cue sheets").click()
    page.get_by_label("Project name").fill("Field guide")
    page.get_by_role("button", name="Create cue sheet").click()
    link("Asset index").click()
    link("Cover note").click()
    page.get_by_label("Publishable credit line").fill(CREDIT)
    page.get_by_role("button", name="Save credit record").click()
    page.get_by_label("Placement (for example Page 06 / figure 2)").fill(PLACEMENT)
    page.get_by_role("button", name="Add placement").click()
    sheet = page.url

    for width in WIDTHS:
        page.set_viewport_size({"width": width, "height": 820})
        page.goto(base)
        check_width(page, width)
        check_text(page.get_by_text(COLLECTION, exact=True), COLLECTION)
        link("Sources").click()
        check_width(page, width)
        check_text(page.get_by_text(COLLECTION, exact=True), COLLECTION)
        check_text(page.get_by_text(str(source), exact=True), str(source))
        tab_to(page, link("Retire collection"))
        if width in (320, 1280):
            shot(f"sources-{width}")
        page.keyboard.press("Enter")
        page.get_by_role("heading", name=f"Retire {COLLECTION}", exact=True).wait_for()
        check_width(page, width)
        check_text(page.get_by_text(str(source), exact=True), str(source))
        tab_to(page, link("Cancel and return to sources"))
        if width in (320, 1280):
            shot(f"retire-{width}")
        page.keyboard.press("Enter")
        link("Retire collection").wait_for()
        require(link("Retire collection").is_visible(), "Cancel must leave the collection active")
        page.goto(sheet)
        check_width(page, width)
        check_text(page.get_by_text(PLACEMENT, exact=True), PLACEMENT)
        check_text(page.get_by_text(CREDIT, exact=True), CREDIT)
        tab_to(page, page.get_by_role("button", name="Remove placement"))
        if width in (320, 1280):
            shot(f"placement-{width}")

    require((source / "Cover note.txt").read_bytes() == b"Original cover notes\n",
            "A layout operation touched an original")
    print(f"PASS: long source/retirement/placement, four views at {len(WIDTHS)} widths, keyboard and cancel")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--browser", help="Chromium executable (defaults to Playwright's)")
    ap.add_argument("--out", type=Path, help="Optional screenshot directory")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve() / FOLDER
        folder.mkdir()
        (folder / "Cover note.txt").write_bytes(b"Original cover notes\n")
        with server(Path(tmp) / "synthetic.sqlite3") as base, sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=args.browser)
            try:
                page = browser.new_page()
                run(page, base, folder, args.out)
            finally:
                browser.close()


if __name__ == "__main__":
    main()
