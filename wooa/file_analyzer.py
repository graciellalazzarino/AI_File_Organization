"""C4 file analyzer: inventory + byte-verified duplicate detection.

SAFETY-CRITICAL (AGENTS.md rule 3): requires line-by-line human review.

Rules (design 7.4 rule 3):
- Group by size, hash candidates with BLAKE2b, then CONFIRM by full byte
  comparison. A hash match alone never forms a group.
- Filenames, timestamps and "(1)" suffixes are never used as evidence.
- A file whose size/mtime differs from the preview, or changes while being
  read, is excluded with SOURCE_CHANGED and never grouped.
- Files are only ever opened read-only. Nothing here writes, moves or deletes.
"""

from __future__ import annotations

import hashlib
import os
from collections import defaultdict
from pathlib import Path

from .models import DuplicateGroup, ErrorCode, FileRecord, StageError
from .scope import PlannedFile, is_reparse_point

CHUNK = 1024 * 1024


class RecordFailed(Exception):
    def __init__(self, record: FileRecord, error: StageError):
        super().__init__(error.message)
        self.record = record
        self.error = error


def inventory(planned: list[PlannedFile]) -> list[FileRecord]:
    """Turn the frozen scope preview into FileRecords (metadata only)."""
    return [
        FileRecord(file_id=f"f{i:04d}", rel_path=p.rel_path, size=p.size,
                   mtime_ns=p.mtime_ns, stable_id=p.stable_id)
        for i, p in enumerate(planned, start=1)
    ]


def _open_checked(root: Path, rec: FileRecord):
    """Open read-only after re-checking the target is still the previewed file."""
    path = root / rec.rel_path
    try:
        st = os.stat(path, follow_symlinks=False)
        if is_reparse_point(st):
            raise RecordFailed(rec, StageError(code=ErrorCode.SOURCE_CHANGED, source_ref=rec.file_id,
                                               message="became a link after preview; not followed"))
        f = open(path, "rb")
    except PermissionError:
        raise RecordFailed(rec, StageError(code=ErrorCode.ACCESS_DENIED, source_ref=rec.file_id,
                                           message="access denied"))
    except FileNotFoundError:
        raise RecordFailed(rec, StageError(code=ErrorCode.SOURCE_CHANGED, source_ref=rec.file_id,
                                           message="file disappeared after preview"))
    except OSError as e:
        raise RecordFailed(rec, StageError(code=ErrorCode.ACCESS_DENIED, source_ref=rec.file_id,
                                           message=f"cannot open: {e.strerror}"))
    _check_unchanged(f, rec, "before reading")
    return f


def _check_unchanged(f, rec: FileRecord, when: str) -> None:
    st = os.fstat(f.fileno())
    if st.st_size != rec.size or st.st_mtime_ns != rec.mtime_ns:
        f.close()
        raise RecordFailed(rec, StageError(code=ErrorCode.SOURCE_CHANGED, source_ref=rec.file_id,
                                           message=f"size or modification time changed ({when})"))


def hash_record(root: Path, rec: FileRecord) -> str:
    h = hashlib.blake2b(digest_size=32)
    f = _open_checked(root, rec)
    with f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
        _check_unchanged(f, rec, "while hashing")
    return h.hexdigest()


def bytes_equal(root: Path, a: FileRecord, b: FileRecord) -> bool:
    """Full byte-for-byte comparison of two files of equal recorded size."""
    if a.size != b.size:
        return False
    fa = _open_checked(root, a)
    try:
        fb = _open_checked(root, b)
    except RecordFailed:
        fa.close()
        raise
    with fa, fb:
        while True:
            ca, cb = fa.read(CHUNK), fb.read(CHUNK)
            if ca != cb:
                equal = False
                break
            if not ca:
                equal = True
                break
        _check_unchanged(fa, a, "during comparison")
        _check_unchanged(fb, b, "during comparison")
    return equal


def _fail(rec: FileRecord, err: StageError, errors: list[StageError]) -> None:
    rec.read_status = "error"
    rec.error = err
    rec.content_hash = None
    errors.append(err)


def _cluster(root: Path, members: list[FileRecord], errors: list[StageError]) -> list[list[FileRecord]]:
    """Split same-hash files into clusters that are confirmed byte-identical."""
    clusters: list[list[FileRecord]] = []
    pending = list(members)
    while pending:
        rep = pending.pop(0)
        cluster, leftover = [rep], []
        rep_failed = False
        for i, m in enumerate(pending):
            try:
                same = bytes_equal(root, rep, m)
            except RecordFailed as e:
                _fail(e.record, e.error, errors)
                if e.record is rep:
                    # Representative is untrusted now; re-examine everyone else.
                    pending = cluster[1:] + leftover + [m] + pending[i + 1:]
                    rep_failed = True
                    break
                continue  # m failed; it is excluded, keep going
            (cluster if same else leftover).append(m)
        if rep_failed:
            continue
        if len(cluster) >= 2:
            clusters.append(cluster)
        pending = leftover
    return clusters


def _still_unchanged(root: Path, rec: FileRecord) -> bool:
    try:
        st = os.stat(root / rec.rel_path, follow_symlinks=False)
    except OSError:
        return False
    return st.st_size == rec.size and st.st_mtime_ns == rec.mtime_ns and not is_reparse_point(st)


def verify(root: Path, records: list[FileRecord]) -> tuple[list[DuplicateGroup], list[StageError]]:
    errors: list[StageError] = []

    by_size: dict[int, list[FileRecord]] = defaultdict(list)
    for r in records:
        if r.read_status == "ok":
            by_size[r.size].append(r)

    by_hash: dict[str, list[FileRecord]] = defaultdict(list)
    for size, group in by_size.items():
        if len(group) < 2:
            for r in group:
                r.hash_note = "not hashed: no other file has the same size"
            continue
        for r in group:
            try:
                r.content_hash = hash_record(root, r)
                by_hash[r.content_hash].append(r)
            except RecordFailed as e:
                _fail(e.record, e.error, errors)

    groups: list[DuplicateGroup] = []
    for digest, members in sorted(by_hash.items()):
        if len(members) < 2:
            continue
        for cluster in _cluster(root, members, errors):
            # Final re-check: anything modified since comparison is dropped.
            confirmed = []
            for r in cluster:
                if _still_unchanged(root, r):
                    confirmed.append(r)
                else:
                    _fail(r, StageError(code=ErrorCode.SOURCE_CHANGED, source_ref=r.file_id,
                                        message="changed after byte comparison"), errors)
            if len(confirmed) < 2:
                continue
            size = confirmed[0].size
            groups.append(DuplicateGroup(
                group_id=f"dup{len(groups) + 1:03d}",
                file_ids=sorted(r.file_id for r in confirmed),
                size=size,
                content_hash=digest,
                redundant_bytes=size * (len(confirmed) - 1),
            ))
    return groups, errors
