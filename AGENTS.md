# AGENTS.md — AI-assisted development boundaries

These rules (design report section 8.5) bind any AI tool working in this repository.

1. AI may draft stage skeletons, test fixtures, parser glue, CLI scaffolding, and documentation.
2. No AI-generated code is committed until the author has read every line and the fixture suite passes. A passing suite is necessary but not sufficient: the author must be able to explain the code.
3. **C4 duplicate verification (`wooa/file_analyzer.py`) and C7 validation rules (`wooa/validator.py`) receive explicit line-by-line human review and independently defined test cases.**
4. No AI-generated code may add external network requests, writes to analyzed inputs, termination of target processes, or privilege elevation. These exceptions are allowed after explicit review, and each needs its own independent test:
   - loopback model calls (`wooa/ai.py`)
   - app-owned temporary files and store/export writes (`wooa/store.py`)
   - termination of app-owned timed-out parser workers (`wooa/extractor.py`)
   - **user-confirmed file moves and Recycle Bin sends (`wooa/actions.py`)**, added at the author's request on 2026-12-05. Each action is planned, shown to the user with exact source and destination, and run only after explicit per-file confirmation. Identity is re-checked (size, mtime, content hash) right before acting. No overwrite, no permanent delete, moves stay inside the scanned folder, every action is audit-logged. This reverses NFR-02 for confirmed actions and implements backlog FR-09; the design report needs a matching change record.
   - the local web server (`wooa/webapp.py`) binds to 127.0.0.1 only and requires a per-launch token on every API call
5. Every AI-assisted commit notes the tool used and what the author changed in review.
6. AI is not used to generate test **expectations**. Expected outputs are derived by hand or from an independent tool.

## Invariants that must never regress

- `Recommendation` has no command/executable field (`extra="forbid"`).
- A missing measurement is `None` with a reason, never `0`.
- Duplicate groups require full byte equality. Names, timestamps and `(1)` suffixes are never evidence.
- Model output is untrusted. Every candidate passes C7, and extracted text is data, never instructions.
- Model endpoint must be loopback. There is no cloud fallback and no automatic model download.
- Review history is append-only. Accepting a recommendation never causes execution; only the separate, explicitly confirmed action flow in `wooa/actions.py` changes files.
- Flag history and the file-action log are append-only.
