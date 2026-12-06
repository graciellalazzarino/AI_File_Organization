"""C7 candidate validator.

SAFETY-CRITICAL (AGENTS.md rule 3): requires line-by-line human review.

Checks (design 7.4 rule 6): schema, every evidence reference exists, category
is valid, no prohibited advice or runnable commands. The model cannot alter a
measured fact, create a duplicate group, or override unknown identity -
it can only produce category candidates for files that have text evidence.
Invalid candidates are rejected and logged; deterministic findings survive.
"""

from __future__ import annotations

import re

from . import PROMPT_VERSION, RULES_VERSION
from .models import (CandidateBatch, ErrorCode, FileRecord, Recommendation, Rejection, StageError,
                     TextEvidence)

# Advice this tool must never give, and things that look like commands.
PROHIBITED = [
    r"\bsafe to (close|delete|remove|end|kill|terminate)\b",
    r"\b(delete|erase|remove|uninstall|terminate|kill|wipe)\b",
    # "format" only when it's about wiping a drive (author, 2026-12-06):
    # "PDF format" or "plain text format" describe a file and are allowed.
    r"\bformat(ting)?\s+(the\s+|your\s+|this\s+|a\s+)?([a-z]:|drive|disk|hard\s*drive|partition|computer|pc)",
    r"\b(end|close) (the )?(process|task)\b",
    r"\b(cmd(\.exe)?|powershell|pwsh|bash|rm|del|rmdir|taskkill|reg|sc)\s+[-/\w]",
    r"```",
    r"\$\(|`",
]
_PROHIBITED_RE = re.compile("|".join(PROHIBITED), re.IGNORECASE)
_SAFE_TO_RE = re.compile(r"\bsafe to\b", re.IGNORECASE)
MAX_RATIONALE = 600


def prohibited_advice(text: str) -> str | None:
    m = _PROHIBITED_RE.search(text)
    return m.group(0) if m else None


def validate_candidates(batch: CandidateBatch, evidence: dict[str, TextEvidence],
                        files: dict[str, FileRecord], category_ids: list[str]
                        ) -> tuple[list[Recommendation], list[Rejection]]:
    recs: list[Recommendation] = []
    rejections: list[Rejection] = []

    for failure in batch.raw_failures:
        if failure.code == ErrorCode.INVALID_CANDIDATE:
            rejections.append(Rejection(candidate={"file_id": failure.source_ref}, code=failure.code,
                                        reason=failure.message))

    versions = {"rules": RULES_VERSION, "prompt": batch.prompt_version or PROMPT_VERSION,
                "model": batch.model, "model_digest": batch.model_digest or "unknown"}

    for c in batch.candidates:
        def reject(reason: str) -> None:
            rejections.append(Rejection(candidate=c.model_dump(), code=ErrorCode.INVALID_CANDIDATE, reason=reason))

        ev = evidence.get(c.file_id)
        if ev is None or ev.read_status != "ok" or c.file_id not in files:
            reject("references a file with no readable evidence")
            continue
        if c.category_id is not None and c.category_id not in category_ids:
            reject(f"category '{c.category_id}' is not an allowed category")
            continue
        unknown_refs = [r for r in c.evidence_refs if r not in ev.refs]
        if unknown_refs:
            reject(f"evidence references do not exist in the extracted text: {unknown_refs}")
            continue
        if c.category_id is not None and not c.evidence_refs:
            reject("a category was proposed without citing any evidence reference")
            continue
        if not c.rationale.strip() or len(c.rationale) > MAX_RATIONALE:
            reject("rationale missing or too long")
            continue
        bad = prohibited_advice(c.rationale)
        if bad:
            reject(f"prohibited advice or command-like text: '{bad}'")
            continue

        name = files[c.file_id].rel_path
        refs = [c.file_id, *(f"{c.file_id}#{r}" for r in c.evidence_refs)]
        if c.category_id is None:
            recs.append(Recommendation(
                id=f"cat-{c.file_id}", kind="manual_review", title=f"No confident category: {name}",
                source_refs=refs, rationale=f"Model abstained: {c.rationale}",
                likely_consequence="Please choose a category yourself (use 'correct').",
                uncertainty="high", method="local model category proposal (abstained)",
                versions=versions, from_model=True))
        else:
            recs.append(Recommendation(
                id=f"cat-{c.file_id}", kind="category_placement",
                title=f"Suggest category '{c.category_id}' for {name}",
                source_refs=refs, rationale=c.rationale,
                likely_consequence=("If accepted, this placement is recorded in the plan only; "
                                    "the file is not moved."),
                uncertainty=c.uncertainty, proposed_category=c.category_id,
                method="local model category proposal", versions=versions, from_model=True))
    return recs, rejections


def unsupported_file_reviews(evidence: list[TextEvidence], files: dict[str, FileRecord],
                             extracted_ids: set[str]) -> list[Recommendation]:
    """FR-05: files that cannot be read are flagged for manual review, not guessed at."""
    recs = []
    for fid, rec in files.items():
        if fid in extracted_ids or rec.read_status != "ok":
            continue
        recs.append(Recommendation(
            id=f"cat-{fid}", kind="manual_review", title=f"Not categorized (unsupported type): {rec.rel_path}",
            source_refs=[fid], rationale="Only PDF, DOCX and TXT contents are read; this file's type is not.",
            likely_consequence="Choose a category yourself if needed.", uncertainty="high",
            method="extension check", versions={"rules": RULES_VERSION}))
    return recs


def validate_deterministic(recs: list[Recommendation]) -> tuple[list[Recommendation], list[StageError]]:
    """Re-check deterministic recommendations against the same rules."""
    ok, problems = [], []
    for r in recs:
        Recommendation.model_validate(r.model_dump())  # schema re-check
        # Process text includes real names/paths, so only the closure-safety
        # claim itself is checked here (NFR-03).
        if r.kind == "process_review" and _SAFE_TO_RE.search(r.rationale + " " + r.likely_consequence):
            problems.append(StageError(code=ErrorCode.INVALID_CANDIDATE, source_ref=r.id,
                                       message="process finding contained closure advice"))
            continue
        ok.append(r)
    return ok, problems


KIND_ORDER = {"read_failure": 0, "process_review": 1, "duplicate_group": 2,
              "category_placement": 3, "manual_review": 4}


def rank(recs: list[Recommendation], weights: dict[str, int]) -> list[Recommendation]:
    """Review order only - never removal authority (design 7.4).

    ``weights`` holds redundant bytes for duplicate findings and measured
    memory for process findings; larger values are reviewed first.
    """
    def key(r: Recommendation):
        return (KIND_ORDER[r.kind], -weights.get(r.id, 0), r.id)

    ranked = sorted(recs, key=key)
    for i, r in enumerate(ranked, start=1):
        r.priority = i
    return ranked
