"""Shared helpers for the fixture suite.

These helpers build INPUTS and run stages. They contain no expected results:
under AGENTS.md rule 6 every expected value in the tests is written by hand
by the author.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from wooa.file_analyzer import inventory, verify
from wooa.models import CandidateBatch, CategoryCandidate, FileRecord, ScanLimits, TextEvidence
from wooa.scope import build_preview

TODO = "TODO: write the expected result by hand, then delete this skip (AGENTS.md rule 6)"


# ---------------------------------------------------------------- file trees
def make_files(root: Path, files: dict[str, bytes]) -> Path:
    """Create files under root. Keys are relative paths, values are contents."""
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
    return root


def tree_fingerprint(root: Path) -> dict[str, str]:
    """Relative path -> content hash, for before/after zero-mutation checks."""
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


# ------------------------------------------------------------------ C2 / C4
def preview_and_inventory(root: Path, limits: ScanLimits | None = None):
    preview, planned = build_preview(root, limits or ScanLimits(), include_processes=False)
    return preview, inventory(planned)


def run_c4(root: Path, records: list[FileRecord] | None = None):
    """Run inventory + duplicate verification.

    Returns (groups_as_sorted_path_lists, errors, records). Groups are given
    as paths, not file ids, so expectations are easy to write by hand.
    """
    if records is None:
        _, records = preview_and_inventory(root)
    groups, errors = verify(root, records)
    path_of = {r.file_id: r.rel_path for r in records}
    as_paths = sorted(sorted(path_of[f] for f in g.file_ids) for g in groups)
    return as_paths, errors, records


# ----------------------------------------------------------------------- C7
def evidence(file_id: str, refs: list[str], text: str = "sample text") -> TextEvidence:
    return TextEvidence(file_id=file_id, content_hash="x", extractor_version="test",
                        refs=refs, text=text, char_count=len(text))


def file_record(file_id: str, rel_path: str) -> FileRecord:
    return FileRecord(file_id=file_id, rel_path=rel_path, size=1, mtime_ns=0, stable_id=None)


def candidate(file_id="f0001", category_id="coursework", rationale="Mentions homework.",
              uncertainty="low", evidence_refs=("page 1",)) -> CategoryCandidate:
    return CategoryCandidate(file_id=file_id, category_id=category_id, rationale=rationale,
                             uncertainty=uncertainty, evidence_refs=list(evidence_refs))


def batch(*cands: CategoryCandidate) -> CandidateBatch:
    return CandidateBatch(model="test-model", model_digest="test", prompt_version="test",
                          candidates=list(cands))
