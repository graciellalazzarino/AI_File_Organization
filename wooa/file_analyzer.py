"""C4 file analyzer: inventory + byte-verified duplicate detection.

SAFETY-CRITICAL (AGENTS.md rule 3): requires line-by-line human review.

Rules (design 7.4 rule 3):
- Group by size, hash candidates with BLAKE2b, then CONFIRM by full byte
  comparison. A hash match alone never forms a group.
- Filenames, timestamps and "(1)" suffixes are never used as evidence.
- Empty (0-byte) files are never grouped; they are labelled separately.
- A file whose size/mtime differs from the preview is compared using its
  current version and reported with a SOURCE_CHANGED warning (design change
  2026-12-06). A file that changes WHILE being read is excluded and never grouped.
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
        # Code review finding (author, 2026-12-06): the path could be swapped
        # between the check above and opening it, so confirm the open handle
        # is the same file (same volume and file ID) that was just checked.
        opened = os.fstat(f.fileno())
        if st.st_ino and (opened.st_ino, opened.st_dev) != (st.st_ino, st.st_dev):
            f.close()
            raise RecordFailed(rec, StageError(code=ErrorCode.SOURCE_CHANGED, source_ref=rec.file_id,
                                               message="the file was replaced while WOOA was opening it"))
    except PermissionError:
        raise RecordFailed(rec, StageError(code=ErrorCode.ACCESS_DENIED, source_ref=rec.file_id,
                                           message="access denied"))
    except FileNotFoundError:
        raise RecordFailed(rec, StageError(code=ErrorCode.SOURCE_CHANGED, source_ref=rec.file_id,
                                           message="file can no longer be found (deleted or moved after the preview)"))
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


def _refresh_changed(root: Path, records: list[FileRecord], errors: list[StageError]) -> None:
    """Design change (author, 2026-12-06), revising NFR-05.

    A file that changed between the preview and this check is NOT excluded any
    more: its size/mtime are refreshed so its *current* contents are compared,
    and a SOURCE_CHANGED warning tells the user it changed. A file that changes
    WHILE being read is still excluded (_check_unchanged), and Move/Recycle
    re-check the file against this refreshed record before acting.
    """
    for r in records:
        if r.read_status != "ok":
            continue
        try:
            st = os.stat(root / r.rel_path, follow_symlinks=False)
        except FileNotFoundError:
            continue  # handled later as "file disappeared after preview"
        except OSError:
            continue  # handled later when the file is opened
        if is_reparse_point(st):
            continue  # handled later: links are never followed
        if st.st_size != r.size or st.st_mtime_ns != r.mtime_ns:
            r.size, r.mtime_ns = st.st_size, st.st_mtime_ns
            errors.append(StageError(code=ErrorCode.SOURCE_CHANGED, source_ref=r.file_id,
                                     message="changed after the preview; WOOA used its current version"))


def verify(root: Path, records: list[FileRecord]) -> tuple[list[DuplicateGroup], list[StageError]]:
    errors: list[StageError] = []
    _refresh_changed(root, records, errors)

    by_size: dict[int, list[FileRecord]] = defaultdict(list)
    for r in records:
        if r.read_status != "ok":
            continue
        if r.size == 0:
            # Design change (author, 2026-12-06): empty files are not reported as
            # duplicates of each other. They are often deliberate placeholders and
            # removing "copies" frees no space; the UI labels them "Empty file".
            r.hash_note = "empty file (0 bytes): not compared as a duplicate"
            continue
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
