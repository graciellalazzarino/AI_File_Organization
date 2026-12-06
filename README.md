# Windows Optimization and Organization Assistant (WOOA)

CEN 4010 Final Project prototype. WOOA scans a folder you choose on your Windows PC, finds exact duplicate files, groups files by type, suggests categories with an optional local AI, and lets you flag, move or recycle files. Each move or recycle needs your own confirmation. The app and optional inference run on your own computer. Version 0.2.0 keeps extracted text in the local report database and includes it in JSON exports.

## Install on a Windows PC (for example, your laptop)

**1. Install Python** (skip if you already have Python 3.12 or newer)
Download it from [python.org/downloads](https://www.python.org/downloads/) and run the installer. **Tick "Add python.exe to PATH"** on the first screen.

**2. Download WOOA**
**[⬇ Download WOOA (ZIP)](https://github.com/graciellalazzarino/AI_File_Organization/archive/refs/heads/main.zip)**. This link always gets the newest version. (You can also click **Code → Download ZIP** on this page. Older versions are under [Releases](https://github.com/graciellalazzarino/AI_File_Organization/releases) / [Tags](https://github.com/graciellalazzarino/AI_File_Organization/tags).)
Right-click the ZIP → **Extract All…**, and put the folder somewhere you'll find it, such as `Documents\WOOA`.

**3. Run setup once**
Open the extracted folder and double-click **`Setup-WOOA.bat`**. It installs the Python packages WOOA needs (about a minute) and doesn't touch your files.
You can read the setup script in Notepad before running it.

**4. Start WOOA**
Double-click **`Start-WOOA.bat`**. Your browser opens WOOA at `http://127.0.0.1:8765/`. Keep the black window open while you use WOOA, and close it when you're done.

**5. Optional: AI category suggestions**
Install [Ollama](https://ollama.com/download), then open PowerShell and run `ollama pull llama3.2:1b` once (about 1.3 GB). Without Ollama, everything else still works; AI suggestions are just skipped.

**Updating later:** download the new release ZIP and extract it over the old folder (or into a new one), then run `Setup-WOOA.bat` again. Your scan history and flags are kept separately in `%LOCALAPPDATA%\WOOA`, so they carry over. [CHANGELOG.md](CHANGELOG.md) lists what changed in each version.

**What WOOA can and can't do:** it can't scan Windows or program folders, and it reads at most 500 files / 500 MB per scan. It only moves files within the folder you scanned, never overwrites, and recycles to the Recycle Bin (never permanent delete). Accepting a category records your choice; it doesn't move anything.

---

## For developers

**Accepting a recommendation records a decision. It never performs an action.** Files are only changed through the separate Move / Recycle flow, which requires explicit per-file confirmation (see below). The tool never ends processes and never permanently deletes files.

## Pipeline (design report section 6)

| Stage | Module | Role |
|---|---|---|
| C1 | `wooa/cli.py` | Scope preview, report display, review, export |
| C2 | `wooa/scope.py`, `wooa/pipeline.py` | Scope gate (one root; rejects system/app/network/cloud folders and links), orchestration, job status |
| C3 | `wooa/process_observer.py` | psutil snapshot without elevation; unknown fields kept as `None` + reason; protected processes flagged |
| C4 | `wooa/file_analyzer.py` | Inventory; duplicates by size → BLAKE2b → **full byte comparison**; files edited after preview are rechecked and flagged, and files changing during verification are excluded |
| C5 | `wooa/extractor.py`, `wooa/extract_worker.py` | PDF/DOCX/TXT text in a separate, timed-out worker process |
| C6 | `wooa/ai.py` | Bounded context, Ollama on loopback only (no proxy, no redirects), resource gate, one doc at a time |
| C7 | `wooa/validator.py`, `wooa/findings.py` | Schema / evidence-reference / category / prohibited-advice checks; deterministic findings; ranking |
| C8 | `wooa/store.py` | SQLite store, append-only review history (enforced by triggers), atomic export |

Data contracts live in `wooa/models.py` (section 7.3).

## Developer setup

Requires Python 3.12+.

```powershell
pip install -e .[dev]
```

### Optional: local AI (C6)

Install [Ollama](https://ollama.com) separately, then pull the model **before** a scan. Scans never download models.

```powershell
$env:OLLAMA_HOST = "127.0.0.1"; $env:OLLAMA_NO_CLOUD = "1"
ollama pull llama3.2:1b
python -m wooa check-ai
```

If the runtime or model is missing, or RAM headroom is too low, the scan still runs. It produces a deterministic **partial** report marked `AI UNAVAILABLE`.

## Web interface (recommended)

```powershell
python -m wooa serve
```

This opens `http://127.0.0.1:8765` in your browser. From the page you can:

1. **Choose where to scan:** quick picks (Downloads, Documents, …), a folder browser, or a typed path.
2. **Scan:** first you see exactly which files will be read, then confirm.
3. **Browse results by file type:** Documents, Images, Video, Audio, Archives, Installers, Code, Other. Each file shows duplicates, AI category suggestions and problems.
4. **Per file:** Flag (with a note; flagged files appear under *Needs your attention*), accept/reject a suggestion, set a category, show the file in Explorer, **Move…** or **Recycle…**.

Move and Recycle change files on disk, so each one needs its own confirmation. You see the exact source and destination, tick a permission box, and the file is re-checked right before the change. Moves stay inside the scanned folder, never overwrite anything, and can be undone. Recycle uses the Windows Recycle Bin. Every action is logged.

The server only accepts connections from this computer. Other devices can't connect yet; that needs authentication and a design change to FR-07.

## Command line

```powershell
python scripts/make_demo_folder.py C:\Users\<you>\wooa_demo     # synthetic fixture
python -m wooa scan C:\Users\<you>\wooa_demo                     # preview -> confirm -> report
python -m wooa scan <folder> --no-ai --no-processes              # deterministic only
python -m wooa show latest
python -m wooa review latest cat-f0004 accept
python -m wooa review latest cat-f0008 correct --category coursework --revision 1
python -m wooa history latest cat-f0008
python -m wooa export latest C:\Users\<you>\Desktop\report.json --redact-paths
```

### Report viewer

Open `dashboard/dashboard.html` in a browser, then choose an exported report JSON. It's read-only and works offline: the file is read locally, and nothing is sent anywhere. Review decisions are still recorded with the CLI.

The store defaults to `%LOCALAPPDATA%\WOOA\wooa.db`. Override it with `--store PATH`.

## Test and demonstrate

The [v0.2.0 release](https://github.com/graciellalazzarino/AI_File_Organization/releases/tag/v0.2.0) is a fixed version for evaluation. To run the fixture suite from the project folder:

~~~powershell
python -m pip install -e ".[dev]"
python -m pytest -q
~~~

The 48 fixtures cover scope, duplicate verification, extraction, the loopback endpoint policy, AI candidate validation, and review and export. See [the fixture inventory](tests/README.md) for the individual checks.

To try the normal and exception paths with synthetic data:

~~~powershell
$demo = Join-Path $env:USERPROFILE ("wooa-demo-" + (Get-Date -Format yyyyMMdd-HHmmss))
python scripts/make_demo_folder.py $demo
python -m wooa --store (Join-Path $env:TEMP "wooa-demo.db") serve
~~~

1. Pick the demo folder, inspect the preview and confirm the scan with AI disabled. For a Word-focused demo, add one synthetic DOCX, an exact copy under a different name, and an edited revision.
2. Compare the renamed homework copy, the two different files called notes.txt, and the two empty files. Open the PDF limitation. In the Word example, check the displayed locations and compare the exact copies with the revision. A PDF export and its source DOCX generally have different bytes.
3. With Ollama ready, run another scan and inspect any proposals and their evidence. A proposal can be valid under the rules while still choosing the wrong category.
4. On a disposable demo file, review the source and destination before confirming a move. Use Undo to restore it.

### Export privacy

JSON exports include extracted document text. The path redaction flag masks selected paths and leaves the extracted text in the JSON. Use the synthetic demo for exports or screenshots you plan to submit or share.

## Known gaps (not yet meeting design gates)

- **Parser isolation (7.4):** C5 runs in a subprocess with a timeout, but CPU, memory and network limits are not OS-enforced yet. Use synthetic or trusted fixtures only.
- **Cancellation:** Ctrl+C ends the job as `cancelled`. There is no deadline or cancel token passed through to each stage yet.
- **Model-proposed new categories (FR-05)** are not implemented. The model only picks from the user's categories or abstains.
- **Process explanations by the model** are not implemented. Process explanations come from a fixed table in C3.
- Network-capture privacy check, NFR timings on the minimum configuration, the category-accuracy evaluation and the usability pilot are not done.
- The fixture suite (48 tests, all passing; see [tests/README.md](tests/README.md)) covers each stage's rules. It doesn't yet cover the web server, the Move/Recycle actions, or the measured performance targets.

## License

Copyright © 2026 Graciella Lazzarino. All rights reserved. See [LICENSE](LICENSE).
