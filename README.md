# Windows Optimization and Organization Assistant (WOOA)

CEN 4010 Final Project prototype. It's an on-demand, **read-only**, **local-only** analysis pipeline for a personal Windows machine. It reports measured facts (memory use, byte-verified duplicate files) and reviewable suggestions (document categories from a local model).

**Accepting a recommendation records a decision. It never performs an action.** Files are only changed through the separate Move / Recycle flow, which requires explicit per-file confirmation (see below). The tool never ends processes and never permanently deletes files.

## Pipeline (design report section 6)

| Stage | Module | Role |
|---|---|---|
| C1 | `wooa/cli.py` | Scope preview, report display, review, export |
| C2 | `wooa/scope.py`, `wooa/pipeline.py` | Scope gate (one root; rejects system/app/network/cloud folders and links), orchestration, job status |
| C3 | `wooa/process_observer.py` | psutil snapshot without elevation; unknown fields kept as `None` + reason; protected processes flagged |
| C4 | `wooa/file_analyzer.py` | Inventory; duplicates by size → BLAKE2b → **full byte comparison**; changed files excluded |
| C5 | `wooa/extractor.py`, `wooa/extract_worker.py` | PDF/DOCX/TXT text in a separate, timed-out worker process |
| C6 | `wooa/ai.py` | Bounded context, Ollama on loopback only (no proxy, no redirects), resource gate, one doc at a time |
| C7 | `wooa/validator.py`, `wooa/findings.py` | Schema / evidence-reference / category / prohibited-advice checks; deterministic findings; ranking |
| C8 | `wooa/store.py` | SQLite store, append-only review history (enforced by triggers), atomic export |

Data contracts live in `wooa/models.py` (section 7.3).

## Setup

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

## Known gaps (not yet meeting design gates)

- **Parser isolation (7.4):** C5 runs in a subprocess with a timeout, but CPU, memory and network limits are not OS-enforced yet. Use synthetic or trusted fixtures only.
- **Cancellation:** Ctrl+C ends the job as `cancelled`. There is no deadline or cancel token passed through to each stage yet.
- **Model-proposed new categories (FR-05)** are not implemented. The model only picks from the user's categories or abstains.
- **Process explanations by the model** are not implemented. Process explanations come from a fixed table in C3.
- Network-capture privacy check, NFR timings on the minimum configuration, the category-accuracy evaluation and the usability pilot are not done.
- The fixture test suite is still to be written (see `tests/README.md` and AGENTS.md rule 6).
