"""Data contracts shared by every stage (design report section 7.3).

Rules encoded here:
- A missing measurement is ``None`` plus a stated reason, never zero.
- ``Recommendation`` has no executable/command field, and ``extra="forbid"``
  means one can never be smuggled in.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import CONFIG_VERSION


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------
# Errors (section 7.4 "Interface errors")
# --------------------------------------------------------------------------
class ErrorCode(StrEnum):
    ACCESS_DENIED = "ACCESS_DENIED"
    SOURCE_CHANGED = "SOURCE_CHANGED"
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    FILE_DAMAGED = "FILE_DAMAGED"  # added 2026-12-06 (author): the file itself is broken
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
    INVALID_CANDIDATE = "INVALID_CANDIDATE"
    REVISION_CONFLICT = "REVISION_CONFLICT"
    EXPORT_FAILED = "EXPORT_FAILED"
    SCOPE_REJECTED = "SCOPE_REJECTED"


class StageError(Strict):
    code: ErrorCode
    message: str
    source_ref: str | None = None  # file_id, rel path, pid, ...


# --------------------------------------------------------------------------
# Scope (C1/C2)
# --------------------------------------------------------------------------
class ScanLimits(Strict):
    max_files: int = 500
    max_total_bytes: int = 500 * 1024 * 1024
    max_extract_file_bytes: int = 10 * 1024 * 1024
    max_docx_uncompressed_bytes: int = 50 * 1024 * 1024
    max_extract_chars: int = 20_000
    max_context_chars_per_file: int = 2_000
    worker_timeout_s: float = 10.0
    model_timeout_s: float = 60.0
    model_num_ctx: int = 2048
    model_num_predict: int = 256
    model_ram_budget_mb: int = 2048
    system_ram_reserve_mb: int = 1024
    top_process_count: int = 10


class ScanRequest(Strict):
    request_id: str = Field(default_factory=lambda: new_id("req"))
    authorized_root: str  # absolute, resolved; exactly one root
    include_processes: bool = True
    category_ids: list[str]
    limits: ScanLimits = Field(default_factory=ScanLimits)
    local_only: Literal[True] = True
    config_version: str = CONFIG_VERSION


class Exclusion(Strict):
    rel_path: str
    reason: str
    code: ErrorCode | None = None


class ScopePreview(Strict):
    """What will be read, shown to the user before any content is read (FR-01)."""

    authorized_root: str
    include_processes: bool
    files: list[str]  # root-relative paths that will be read
    total_bytes: int
    exclusions: list[Exclusion]
    limit_notice: str | None = None


# --------------------------------------------------------------------------
# C3 process snapshot
# --------------------------------------------------------------------------
class ProcessRecord(Strict):
    pid: int
    name: str | None
    exe: str | None
    username: str | None
    create_time: float | None
    memory_bytes: int | None
    # field name -> reason it could not be read (e.g. "access denied")
    unavailable: dict[str, str] = Field(default_factory=dict)
    protected: bool = False
    protected_reason: str | None = None
    identity_known: bool = False
    explanation: str | None = None  # deterministic plain-language note


class ProcessSnapshot(Strict):
    snapshot_id: str = Field(default_factory=lambda: new_id("snap"))
    sample_time: datetime
    total_ram: int | None
    system_used_memory: int | None
    system_memory_metric: str
    memory_metric_name: str
    processes: list[ProcessRecord]
    errors: list[StageError] = Field(default_factory=list)
    duration_s: float | None = None


# --------------------------------------------------------------------------
# C4 files and duplicates
# --------------------------------------------------------------------------
class FileRecord(Strict):
    file_id: str
    rel_path: str
    size: int
    mtime_ns: int
    stable_id: str | None  # volume serial + file index where available
    content_hash: str | None = None
    hash_note: str | None = None  # why there is no hash, when None
    read_status: Literal["ok", "error"] = "ok"
    error: StageError | None = None


class DuplicateGroup(Strict):
    group_id: str
    file_ids: list[str]
    size: int
    content_hash: str
    method: str = "size -> blake2b -> full byte comparison"
    # Assumes one copy per group is kept; informational, never an instruction.
    redundant_bytes: int


# --------------------------------------------------------------------------
# C5 text evidence
# --------------------------------------------------------------------------
class TextEvidence(Strict):
    file_id: str
    content_hash: str | None
    extractor_version: str
    refs: list[str] = Field(default_factory=list)  # "page 1", "paragraph 3", ...
    # Design change (author, 2026-12-06, FR-08): the text WOOA read is kept in the
    # local store and included in the export, like a full receipt of the scan.
    text: str = ""
    char_count: int = 0
    truncated: bool = False
    read_status: Literal["ok", "error"] = "ok"
    error: StageError | None = None


# --------------------------------------------------------------------------
# C6 candidates (untrusted model output) and C7 output
# --------------------------------------------------------------------------
Uncertainty = Literal["low", "medium", "high"]


class CategoryCandidate(Strict):
    file_id: str
    category_id: str | None  # None = abstain
    rationale: str
    uncertainty: Uncertainty
    evidence_refs: list[str]


class CandidateBatch(Strict):
    model: str
    model_digest: str | None
    prompt_version: str
    candidates: list[CategoryCandidate]
    raw_failures: list[StageError] = Field(default_factory=list)


RecKind = Literal[
    "read_failure",
    "process_review",
    "duplicate_group",
    "category_placement",
    "manual_review",
]
ReviewStatus = Literal["pending_review", "accepted", "rejected", "deferred", "corrected"]


class Recommendation(Strict):
    id: str
    kind: RecKind
    title: str
    source_refs: list[str]
    rationale: str
    likely_consequence: str
    uncertainty: Uncertainty
    priority: int = 0
    proposed_category: str | None = None
    method: str
    versions: dict[str, str]
    review_status: ReviewStatus = "pending_review"
    revision: int = 1
    from_model: bool = False


class Rejection(Strict):
    candidate: dict
    code: ErrorCode
    reason: str


class ReviewEvent(Strict):
    event_id: str = Field(default_factory=lambda: new_id("evt"))
    report_id: str
    recommendation_id: str
    expected_revision: int
    decision: Literal["accepted", "rejected", "deferred", "corrected"]
    correction: dict | None = None
    timestamp: datetime = Field(default_factory=utc_now)


JobStatus = Literal[
    "created", "scope_confirmed", "collecting", "analyzing",
    "ready", "partial", "cancelled", "failed",
]


class AnalysisReport(Strict):
    report_id: str = Field(default_factory=lambda: new_id("rpt"))
    created_at: datetime = Field(default_factory=utc_now)
    job_status: JobStatus = "created"
    request: ScanRequest
    scope: ScopePreview
    snapshot: ProcessSnapshot | None = None
    files: list[FileRecord] = Field(default_factory=list)
    duplicate_groups: list[DuplicateGroup] = Field(default_factory=list)
    evidence: list[TextEvidence] = Field(default_factory=list)
    recommendations: list[Recommendation] = Field(default_factory=list)
    rejections: list[Rejection] = Field(default_factory=list)
    limitations: list[StageError] = Field(default_factory=list)
    ai_status: str = "not attempted"
    versions: dict[str, str] = Field(default_factory=dict)
    timings_s: dict[str, float] = Field(default_factory=dict)
