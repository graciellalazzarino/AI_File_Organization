# Changelog

Each release is listed here, newest first. Version numbers follow `MAJOR.MINOR.PATCH`:
- a new feature bumps MINOR (0.1.0 → 0.2.0)
- a fix only bumps PATCH (0.2.0 → 0.2.1)

## [0.3.0] - 2026-12-06

### Fixed (from the author's line-by-line code review, see CODE_REVIEW.md)
- **Undo** now checks the same folder boundaries as Move: both paths must stay inside the scanned folder, with no links in the folder chain.
- **Recycle** now confirms the file actually went into the Windows Recycle Bin, and warns if it can't confirm that.
- **Duplicate checker** confirms it opened the same file it just checked, and skips a file that was swapped in between. The "edited during the scan" message now says only what WOOA did.
- **AI checker** no longer rejects harmless uses of "format" (like "PDF format"); it still blocks formatting a drive. Two new tests (rows 14–15): 50 tests in total.

### Changed
- The demo PDF message now says the PDF has no readable text instead of assuming it's a scanned image.
- Page display fixes: no stray "null" text, and no AI reason shown on recycled files.
- Final project report added with a demo screenshot.

## [0.2.0] - 2026-12-06

The 48 passing fixtures cover six areas: scan scope, duplicate verification, extraction, local AI endpoint policy, candidate validation, and history/export. The process snapshot, browser server and confirmed file actions do not have dedicated automated fixtures.

### Changed
- **Design change (§7.4 rule 3):** empty (0-byte) files are no longer reported as duplicates of each other. They're shown with an "Empty file" label instead, because they're often deliberate placeholders and removing "copies" frees no space. Rules version is now `rules-0.2`.
- **Design change (NFR-05):** a file edited after the scan preview is no longer dropped. WOOA re-checks its current contents, can still show it as a duplicate, and shows the warning "Edited during the scan". A file that changes *while* WOOA is reading it is still excluded, and Move/Recycle still re-check the file before acting.
- Password-protected PDFs are now reported as `ACCESS_DENIED` (was `UNSUPPORTED_FORMAT`).
- **Design change (FR-08, §7.3):** the export is now a full record of the scan and **includes the text WOOA read from each document**. That text is kept in WOOA's local database (`%LOCALAPPDATA%\WOOA`) instead of being discarded after each scan. Share exports only with people who may see those documents.
- A category you set yourself now counts as **accepted** right away. The AI's original suggestion stays in the history as the earlier version.
- A page that's out of date (for example, a second tab) now refreshes itself when you click on a file that was changed elsewhere.
- Files that were cut short for the AI now say so on their card ("✂ Cut short").

### Added
- New error code `FILE_DAMAGED` for files that are broken or corrupted (for example a `.docx` that isn't a real Word file). Update the design's §7.4 "Interface errors" list.
- **48 fixture tests, all passing**, covering the duplicate checker, AI safety checks, scan folder rules, document reading, local-only AI, and history/export. Every expected result was decided by the author; see `tests/README.md`.
- The document reader's version is now `extract-0.2`.

## [0.1.0] - 2026-12-05

First release.

### Added
- **Web interface** (`Start-WOOA.bat` or `python -m wooa serve`), running on this computer only:
  - choose a folder with quick picks (Downloads, Documents, …), the Windows folder picker, a list, or a typed path
  - see exactly which files will be read, then confirm the scan
  - results grouped by file type: Documents, Images, Video, Audio, Archives, Installers & programs, Code & data, Other
  - per file: flag with a note ("Needs your attention" list), accept or reject the AI's category, set a category, show in Explorer
  - **Move** (within the scanned folder, undo available) and **Recycle** (Windows Recycle Bin). Each needs an explicit per-file confirmation and a fresh check that the file is unchanged.
  - duplicate status updates when one copy is recycled
  - memory-use snapshot of running programs (information only)
  - previous scans list
- **Analysis pipeline:**
  - scope gate that refuses system, app, network and cloud folders
  - byte-verified duplicate detection (names are never used as evidence)
  - PDF/DOCX/TXT text extraction in an isolated worker
  - optional local AI categories via Ollama (loopback only), with a validator that rejects unsafe or unsupported suggestions
- **History:** append-only history of review decisions, flags and file actions (SQLite in `%LOCALAPPDATA%\WOOA`)
- **Command line:** `scan`, `show`, `review`, `history`, `export`, `check-ai`
- `Setup-WOOA.bat` and `Start-WOOA.bat` for one-click install and launch
- Report viewer (`dashboard/dashboard.html`), demo folder script, 48 fixture test skeletons (expected results still to be written by the author)

### Known limitations
- Scans up to 500 files / 500 MB per folder.
- The small AI model (llama3.2:1b) often picks the wrong category; review every suggestion.
- The parser worker isn't OS-sandboxed yet; scan your own files, not untrusted downloads.
- Works on this computer only; there's no access from other devices.
