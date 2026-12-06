"""C5 document extractor: runs extract_worker.py in a separate, timed-out process.

Only the app-owned worker is ever terminated on timeout (AGENTS.md rule 4).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from . import EXTRACTOR_VERSION
from .models import ErrorCode, FileRecord, ScanLimits, StageError, TextEvidence

SUPPORTED = {".txt", ".pdf", ".docx"}
KNOWN_LIMITED = {".doc"}  # reported with a specific limitation message
PKG_PARENT = str(Path(__file__).resolve().parent.parent)


def should_extract(rec: FileRecord) -> bool:
    return Path(rec.rel_path).suffix.lower() in SUPPORTED | KNOWN_LIMITED


def _err(rec: FileRecord, code: ErrorCode, msg: str) -> TextEvidence:
    return TextEvidence(file_id=rec.file_id, content_hash=None, extractor_version=EXTRACTOR_VERSION,
                        read_status="error",
                        error=StageError(code=code, message=msg, source_ref=rec.file_id))


def extract(root: Path, rec: FileRecord, limits: ScanLimits) -> TextEvidence:
    path = root / rec.rel_path
    # Re-check metadata immediately before extraction (design 7.3 FileRecord).
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        return _err(rec, ErrorCode.SOURCE_CHANGED, "file missing or unreadable at extraction time")
    if st.st_size != rec.size or st.st_mtime_ns != rec.mtime_ns:
        return _err(rec, ErrorCode.SOURCE_CHANGED, "file changed after preview")
    if rec.size > limits.max_extract_file_bytes:
        return _err(rec, ErrorCode.LIMIT_EXCEEDED,
                    f"larger than {limits.max_extract_file_bytes // (1024 * 1024)} MB extraction cap")

    env = {k: v for k, v in os.environ.items() if k in ("SYSTEMROOT", "SystemRoot", "TEMP", "TMP", "PATH")}
    env["PYTHONPATH"] = PKG_PARENT
    cmd = [sys.executable, "-m", "wooa.extract_worker", str(path), Path(rec.rel_path).suffix,
           str(limits.max_extract_file_bytes), str(limits.max_extract_chars),
           str(limits.max_docx_uncompressed_bytes)]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=limits.worker_timeout_s,
                              env=env, cwd=PKG_PARENT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        # subprocess.run kills only its own child on timeout.
        return _err(rec, ErrorCode.LIMIT_EXCEEDED, f"extraction exceeded {limits.worker_timeout_s:.0f}s and was stopped")

    try:
        result = json.loads(proc.stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _err(rec, ErrorCode.UNSUPPORTED_FORMAT, f"extractor worker failed (exit {proc.returncode})")

    if not result.get("ok"):
        return _err(rec, ErrorCode(result["code"]), result["message"])
    text = result["text"]
    return TextEvidence(file_id=rec.file_id, content_hash=result["content_hash"],
                        extractor_version=EXTRACTOR_VERSION, refs=result["refs"], text=text,
                        char_count=result["content_chars"], truncated=result["truncated"])
