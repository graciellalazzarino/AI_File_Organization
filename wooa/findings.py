"""Deterministic findings: turn measured facts (C3) and verified duplicate
groups (C4) into recommendations WITHOUT any model involvement.

These go to C7 for validation alongside model candidates, so a model failure
can never hide a measured finding (design 7.4 "Deterministic fact path").
"""

from __future__ import annotations

from . import RULES_VERSION
from .models import (DuplicateGroup, ErrorCode, FileRecord, ProcessSnapshot, Recommendation, StageError,
                     TextEvidence)

MB = 1024 * 1024


def _mb(n: int | None) -> str:
    return "unavailable" if n is None else f"{n / MB:,.0f} MB"


def process_findings(snap: ProcessSnapshot, top_n: int) -> list[Recommendation]:
    measured = [p for p in snap.processes if p.memory_bytes is not None]
    top = sorted(measured, key=lambda p: (-p.memory_bytes, p.pid))[:top_n]
    recs = []
    for p in top:
        name = p.name or f"PID {p.pid} (name unavailable)"
        bits = [f"{name} is using {_mb(p.memory_bytes)} of memory ({snap.memory_metric_name})"
                f" at {snap.sample_time:%Y-%m-%d %H:%M:%S} UTC."]
        if p.explanation:
            bits.append(p.explanation)
        if p.unavailable:
            bits.append("Could not read: " + ", ".join(f"{k} ({v})" for k, v in sorted(p.unavailable.items())) + ".")
        if p.protected:
            consequence = (f"Protected ({p.protected_reason}). Closing it could destabilize Windows or reduce "
                           "security protection. No closure is recommended.")
            uncertainty = "low"
        elif not p.identity_known:
            consequence = ("Identity could not be fully read, so this tool makes no closure recommendation. "
                           "Investigate the name/path manually if it concerns you.")
            uncertainty = "high"
        else:
            consequence = ("Informational only: high memory use alone does not mean a process is unneeded. "
                           f"Executable: {p.exe}.")
            uncertainty = "medium"
        recs.append(Recommendation(
            id=f"proc-{p.pid}",
            kind="process_review",
            title=f"High memory use: {name}",
            source_refs=[f"{snap.snapshot_id}:pid={p.pid}"],
            rationale=" ".join(bits),
            likely_consequence=consequence,
            uncertainty=uncertainty,
            method="psutil snapshot, ranked by memory",
            versions={"rules": RULES_VERSION},
        ))
    return recs


def duplicate_findings(groups: list[DuplicateGroup], files: dict[str, FileRecord]) -> list[Recommendation]:
    recs = []
    for g in groups:
        paths = [files[f].rel_path for f in g.file_ids]
        recs.append(Recommendation(
            id=f"dup-{g.group_id}",
            kind="duplicate_group",
            title=f"{len(g.file_ids)} byte-identical files ({_mb(g.size) if g.size >= MB else f'{g.size} bytes'} each)",
            source_refs=[g.group_id, *g.file_ids],
            rationale=("These files have identical content, confirmed by a full byte-for-byte comparison "
                       "(names were not used): " + "; ".join(paths)),
            likely_consequence=(f"If only one copy were kept, about {g.redundant_bytes:,} bytes would be redundant. "
                                "Nothing is deleted by this tool; check which location you actually use first."),
            uncertainty="low",
            method=g.method,
            versions={"rules": RULES_VERSION},
        ))
    return recs


def empty_document_findings(evidence: list[TextEvidence], files: dict[str, FileRecord]) -> list[Recommendation]:
    """Readable documents with no text are flagged, never sent to the model."""
    return [Recommendation(
        id=f"cat-{e.file_id}", kind="manual_review",
        title=f"No text to categorize: {files[e.file_id].rel_path}",
        source_refs=[e.file_id], rationale="The document was read but contains no text.",
        likely_consequence="Choose a category yourself if needed.", uncertainty="high",
        method="extraction result check", versions={"rules": RULES_VERSION})
        for e in evidence if e.read_status == "ok" and e.char_count == 0]


def read_failure_findings(errors: list[StageError], evidence: list[TextEvidence],
                          files: dict[str, FileRecord]) -> list[Recommendation]:
    recs = []
    seen = set()
    all_errors = list(errors) + [e.error for e in evidence if e.error]
    for err in all_errors:
        key = (err.source_ref, err.code, err.message)
        if key in seen:
            continue
        seen.add(key)
        where = files[err.source_ref].rel_path if err.source_ref in files else (err.source_ref or "scan")
        rec = files.get(err.source_ref)
        if err.code == ErrorCode.SOURCE_CHANGED and rec is not None and rec.read_status == "ok":
            # Warning, not a failure: the file was re-checked with its current contents.
            recs.append(Recommendation(
                id=f"err-{len(recs) + 1:03d}",
                kind="read_failure",
                title=f"Edited during the scan: {where}",
                source_refs=[err.source_ref],
                rationale="This file changed after the scan started. WOOA re-checked it, and the results use its newest version.",
                likely_consequence="Nothing was changed by WOOA. If you're still editing the file, scan again when you're done.",
                uncertainty="low",
                method="pipeline change check",
                versions={"rules": RULES_VERSION},
            ))
            continue
        recs.append(Recommendation(
            id=f"err-{len(recs) + 1:03d}",
            kind="read_failure",
            title=f"Could not fully analyze: {where}",
            source_refs=[err.source_ref] if err.source_ref else [],
            rationale=f"{err.code}: {err.message}.",
            likely_consequence=("Results that depend on reading this item are incomplete. "
                                "It was not modified."),
            uncertainty="low",
            method="pipeline limitation record",
            versions={"rules": RULES_VERSION},
        ))
    return recs
