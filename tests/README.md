# Fixture test suite

50 tests, all passing. Run them with:

```powershell
python -m pytest -v
```

Every **expected result** was decided by the author (AGENTS.md rule 6). The AI only wrote the setup code that builds each small test folder or test input. Where an answer changed WOOA's design, the test file says so in a comment, and [CHANGELOG.md](../CHANGELOG.md) records the change.

| File | Stage | Tests | What it proves |
|---|---|---|---|
| `test_c4_duplicates.py` | C4 duplicate checker | 7 | Renamed copies are grouped; same name, same size, or empty files are not; edited or deleted files are handled |
| `test_c7_validator.py` | C7 AI safety checks | 15 | Unknown categories, made-up evidence, deletion advice, drive formatting and commands are rejected; content that only mentions deleting, or a file format, is kept |
| `test_c2_scope.py` | C2 scan folder rules | 8 | System, program, network, whole-drive and app-data folders are refused; limits are announced; links aren't followed |
| `test_c5_extractor.py` | C5 document reading | 8 | Text, Word and PDF reading; image-only, password-protected, damaged, old-format and oversized files; long files cut short |
| `test_c6_ai.py` | C6 local AI | 6 | Only this computer's AI is allowed; AI reported unavailable when Ollama isn't running |
| `test_c8_store.py` | C8 history and export | 6 | Decisions, corrections and history; stale tabs refused; history can't be deleted; export contents; a scan changes no files |

Each test builds its own files in a temporary folder that pytest deletes afterwards. No test reads or changes your real files.

`scripts/make_demo_folder.py` builds a larger demo folder for trying the web interface by hand.
