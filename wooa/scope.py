"""C2 scope gate: validate and freeze the one authorized root, then build the
preview of exactly what will be read (FR-01, design 7.4 rule 1).

Nothing in this module opens file *contents*; it only reads directory entries
and metadata.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from .models import ErrorCode, Exclusion, ScanLimits, ScopePreview

REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class ScopeRejected(Exception):
    """The requested root is not allowed. Raised before any stage runs."""


def _env_paths(*names: str) -> list[Path]:
    out = []
    for n in names:
        v = os.environ.get(n)
        if v:
            out.append(Path(v).resolve())
    return out


def _app_dirs() -> list[Path]:
    """System and application directories that are never user-data scope."""
    dirs = _env_paths("SystemRoot", "ProgramFiles", "ProgramFiles(x86)",
                      "ProgramData", "APPDATA", "LOCALAPPDATA")
    return dirs


def _cloud_dirs() -> list[Path]:
    dirs = _env_paths("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
    home = Path.home()
    for name in ("Dropbox", "Google Drive", "iCloudDrive", "Box"):
        p = home / name
        if p.exists():
            dirs.append(p.resolve())
    return dirs


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def is_reparse_point(st: os.stat_result) -> bool:
    """True for symlinks, junctions and other Windows reparse points."""
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & REPARSE) or stat.S_ISLNK(st.st_mode)


def validate_root(raw: str, allow_cloud_synced: bool = False) -> Path:
    """Return the resolved root or raise ScopeRejected with a plain reason."""
    if raw.startswith("\\\\") or raw.startswith("//"):
        raise ScopeRejected("Network (UNC) locations are not analyzed.")
    p = Path(raw)
    if not p.is_absolute():
        p = Path.cwd() / p
    try:
        st = os.stat(p, follow_symlinks=False)
    except FileNotFoundError:
        raise ScopeRejected(f"Folder does not exist: {p}")
    except PermissionError:
        raise ScopeRejected(f"Permission denied reading: {p}")
    if is_reparse_point(st):
        raise ScopeRejected("The selected folder is a link or junction; select its real target instead.")
    if not stat.S_ISDIR(st.st_mode):
        raise ScopeRejected("Select a folder, not a file.")
    root = p.resolve()
    if root.parent == root:
        raise ScopeRejected("A whole drive cannot be selected; choose a specific folder.")
    for d in _app_dirs():
        if _is_within(root, d) or root == d:
            raise ScopeRejected(f"System/application directory is out of scope: {d}")
    if not allow_cloud_synced:
        for d in _cloud_dirs():
            if _is_within(root, d):
                raise ScopeRejected(
                    f"Cloud-synced location ({d}). Re-run with --allow-cloud-synced to approve it.")
    return root


@dataclass
class PlannedFile:
    rel_path: str
    size: int
    mtime_ns: int
    stable_id: str | None


def stable_id_of(st: os.stat_result) -> str | None:
    if getattr(st, "st_ino", 0) and getattr(st, "st_dev", 0):
        return f"{st.st_dev:x}:{st.st_ino:x}"
    return None


def build_preview(root: Path, limits: ScanLimits, include_processes: bool
                  ) -> tuple[ScopePreview, list[PlannedFile]]:
    """Walk the root without following links and list what would be read."""
    planned: list[PlannedFile] = []
    exclusions: list[Exclusion] = []
    total = 0
    over_limit = 0
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            entries = sorted(os.scandir(d), key=lambda e: e.name.lower())
        except PermissionError:
            exclusions.append(Exclusion(rel_path=_rel(d, root), reason="access denied",
                                        code=ErrorCode.ACCESS_DENIED))
            continue
        except OSError as e:
            exclusions.append(Exclusion(rel_path=_rel(d, root), reason=f"cannot list: {e.strerror}",
                                        code=ErrorCode.ACCESS_DENIED))
            continue
        subdirs = []
        for entry in entries:
            path = Path(entry.path)
            rel = _rel(path, root)
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError as e:
                exclusions.append(Exclusion(rel_path=rel, reason=f"cannot stat: {e.strerror}",
                                            code=ErrorCode.ACCESS_DENIED))
                continue
            if is_reparse_point(st):
                exclusions.append(Exclusion(rel_path=rel, reason="link/junction not followed"))
                continue
            # Defence in depth: the real path must still be inside the root.
            if not _is_within(path.resolve(), root):
                exclusions.append(Exclusion(rel_path=rel, reason="resolves outside the selected folder"))
                continue
            if stat.S_ISDIR(st.st_mode):
                subdirs.append(path)
            elif stat.S_ISREG(st.st_mode):
                if len(planned) >= limits.max_files or total + st.st_size > limits.max_total_bytes:
                    over_limit += 1
                    continue
                planned.append(PlannedFile(rel, st.st_size, st.st_mtime_ns, stable_id_of(st)))
                total += st.st_size
            else:
                exclusions.append(Exclusion(rel_path=rel, reason="not a regular file"))
        stack.extend(reversed(subdirs))

    notice = None
    if over_limit:
        notice = (f"{over_limit} file(s) were NOT included because the scan limit is "
                  f"{limits.max_files} files / {limits.max_total_bytes // (1024 * 1024)} MB.")
    preview = ScopePreview(
        authorized_root=str(root), include_processes=include_processes,
        files=[p.rel_path for p in planned], total_bytes=total,
        exclusions=exclusions, limit_notice=notice,
    )
    return preview, planned


def _rel(path: Path, root: Path) -> str:
    try:
        r = path.relative_to(root)
        return "." if str(r) == "." else r.as_posix()
    except ValueError:
        return str(path)
