# Creditloom

An offline asset index and production credit desk for editors, designers, teachers and small studios. Remember who made a file, where it came from, and which deliverables use it. Track **exact bytes** across renamed folders, export the credits for an individual production, and keep an unchanged record of what shipped.

**No hosted service, account, database server or runtime packages.** Python 3.10+ with SQLite and a modern browser. Creditloom reads originals; it never edits, moves or deletes media.

## Get started

Extract this folder. Open a terminal **in the folder containing this README**, then run:

```sh
python -m creditloom serve --open
```

On Windows, `Start-Creditloom.cmd` launches the same command with the Python launcher. If your interpreter is called `python3`, use that instead. Keep the terminal open. The local address is printed even if the browser cannot launch automatically; Ctrl+C stops the server. Future launches use the same catalog.

**Try the sample separately:** From an empty working location using the source checkout, run the following. The first command creates a separate database and seven original example files. Run it only once; the second command can be repeated.

```sh
python -m creditloom --db ./coastline-demo.sqlite3 demo ./coastline-originals
python -m creditloom --db ./coastline-demo.sqlite3 serve --open
```

1. In **Sources**, enter a collection name and the absolute folder containing your media. Indexing scans supported files recursively in place. Hidden entries and symbolic links are skipped. Choose non-overlapping sources: an indexed parent already includes its child folders. You can retire a collection without changing the media or deleting catalog history, then resume it later.
2. In **Asset index**, use a title, creator, tag, relative path or collection name to search. Words combine. Filter by media family, missing notes, multiple copies, or files missing at the last scan. Open a record and fill the source, usage-terms note and credit text. Notes apply to identical bytes, not merely identical names.
3. Create a production in **Cue sheets**. From an asset record choose that cue sheet and describe the placement, e.g. “Page 06 / figure 2”. A source can appear more than once, with different placements. Removing a placement never removes the file.
4. Open the cue sheet. Resolve incomplete notes; **lock an edition** once the set is ready. Creditloom rereads local bytes before accepting it. The edition stores its own manifest. Subsequent edits can be compared without rewriting the saved handoff.
5. Download a CSV per placement, a JSON manifest or a deduplicated text credit sheet. Export from the edition page, not the working page, to obtain the original handoff. Files themselves are not included. Creditloom records your decisions; it does not judge the legal sufficiency of permissions.

## Everyday cases

| Event | What happens |
| --- | --- |
| An external drive is disconnected | Last-seen entries remain searchable. Locking fails if a file no longer has an exact readable copy. A failed rescan does not mark everything missing. |
| A file is renamed or copied | After rescanning, a matching digest keeps the same asset and annotations; available copies can be filtered. |
| A file at the same path is edited | Rescanning creates a new asset. The prior project's placement continues to identify the original bytes, not the replacement. |
| A second browser tab edits a credit | A stale save is refused; reopen the asset to see the newer record. |
| A late credit correction arrives | Working exports change; the old edition stays unchanged and its comparison names the affected fields. |

## Command line

Global options belong before the command. The default database is `%LOCALAPPDATA%/Creditloom/catalog.sqlite3` on Windows, `~/Library/Application Support/Creditloom/catalog.sqlite3` on macOS, and `$XDG_DATA_HOME/Creditloom/catalog.sqlite3` (default `~/.local/share`) on Linux. `list` prints project IDs and absolute source locations; keep this output private.

```sh
python -m creditloom scan "/absolute/path/to/plates" --name Plates
python -m creditloom search "poster winter" --kind Image --page 1
python -m creditloom list
python -m creditloom retire "Old drive"
python -m creditloom export 1 --format csv > cue-sheet.csv
python -m creditloom export 1 --edition 1 --format txt > print-credits.txt
python -m creditloom backup "studio-backup.sqlite3"
```

To restore/move, open the copy with `--db`; backup never overwrites an existing file. If a drive has moved, rebind its collection explicitly: `python -m creditloom --db studio-backup.sqlite3 scan "/new/path" --name Plates --rebind`. This refreshes location state and preserves assets and editions. Rebinding may not overlap another active source. Retiring a collection marks its locations inactive; its notes and placements remain. Resume through Sources or the original scan command. The database backup includes **metadata and source paths, not originals**. Manifests omit catalog location paths but include any sensitive text you enter yourself.

Alternatively install the supplied wheel with `python -m pip install --no-deps path/to/creditloom-0.1.1-py3-none-any.whl`; use `creditloom` or `python -m creditloom`. The source tree also runs directly without pip or network access.

## Upgrading a 0.1.0 catalog

0.1.1 migrates the catalog format from SQLite schema 1 to 2 when first opened; create a backup with 0.1.0 before upgrading. Older overlapping roots are reported in Sources. Copy counts in the working catalog now count **distinct normalized last-indexed paths**, not collection membership (hard links and mounted aliases are not independently verified storage copies). If overlapping roots exist, retire the redundant source or rebind it to a separate folder, then rescan the remaining active source. Neither operation changes media. Existing locked manifests are unchanged historical records. If you need to reopen in 0.1.0, use the unchanged pre-upgrade backup.

## Supported files and limits

Indexing determines the media family by file extension, not by decoding its contents. It supports common raster/vector, audio, moving-image, design and document extensions (complete list in `creditloom/catalog.py`). Up to 8 MiB, PNG/JPEG/GIF/WebP can be previewed if the current bytes and signature match the catalog. All others get a type marker. No EXIF/IPTC import, OCR, face analysis, audio playback, legal clearance, multi-user accounts or public hosting. It is not a backup of source media.

SHA-256 is used only for ordinary byte identity. Re-indexing reads every supported file; this favors deterministic correctness over incremental speed. Edition locking checks at least one full matching copy per distinct placed asset. Keep large media on a local or mounted drive, not an intermittently accessible network share. Searches use SQLite LIKE (ASCII case folding by default); accented and non-Latin letters are supported but may require matching case.

## Engineering

- [Architecture and delivery roadmap](docs/ARCHITECTURE.md)
- [Product research and visual choices](docs/DESIGN.md)
- [Validation record](docs/QA.md)

```sh
python -m unittest discover -s tests -v
```

The integration suite launches the real CLI and a temporary loopback server. Browser acceptance is separate: install Playwright in your test environment, then run `python tests/browser_acceptance.py --browser /path/to/chrome --out ./screenshots`. No dependency is required for normal use.

MIT licensed. Demo graphics and text are original, generated locally; no third-party media is bundled.
