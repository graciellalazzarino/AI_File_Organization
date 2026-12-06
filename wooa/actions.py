"""User-confirmed file actions (FR-09: execute only the approved plan).

SAFETY-CRITICAL. This is the ONLY module in WOOA that changes user files.
Added at the author's request; it reverses NFR-02 for actions the user
explicitly confirms, and needs line-by-line review plus independent tests
(AGENTS.md rules 3 and 4).

Two-step protocol - nothing happens on the first call:
  1. plan(...)    -> re-checks the file and returns a single-use token plus
                     an exact description (file, from, to) for the user.
  2. execute(tok) -> only after the user confirms that exact description.
                     Re-checks identity again (size, mtime AND content hash),
                     then acts and writes an audit-log entry.

Safety rules:
- Only files inside the scanned folder, matching the scan record.
- Moves stay inside the scanned folder and NEVER overwrite an existing file.
- "Recycle" uses the Windows Recycle Bin (recoverable), only on fixed local
  drives; Windows warns before anything would be permanently deleted.
- No permanent delete, no rename-over, no elevation.
- Moves can be undone if the moved file is unchanged and its old spot is free.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import secrets
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from .models import AnalysisReport
from .scope import is_reparse_point

TOKEN_TTL_S = 300
_INVALID_PART = re.compile(r'[<>:"|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class ActionError(Exception):
    """Plain-language reason an action was refused. Nothing was changed."""


@dataclass
class PlannedAction:
    token: str
    report_id: str
    file_id: str
    action: str  # "move" | "recycle"
    root: Path
    source: Path
    destination: Path | None
    size: int
    mtime_ns: int
    content_hash: str
    created: float

    def describe(self) -> dict:
        return {"token": self.token, "action": self.action, "file": self.source.name,
                "from": str(self.source), "to": str(self.destination) if self.destination else "Recycle Bin",
                "size": self.size, "expires_in_s": TOKEN_TTL_S}


def _hash(path: Path) -> str:
    h = hashlib.blake2b(digest_size=32)
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def clean_subfolder(raw: str) -> Path:
    """Validate a user-typed subfolder like 'coursework' or 'school/2026'."""
    parts = [p.strip() for p in re.split(r"[\\/]+", raw or "") if p.strip()]
    if not parts:
        raise ActionError("Enter a folder name to move the file into.")
    if len(parts) > 3:
        raise ActionError("Use at most 3 folder levels.")
    for p in parts:
        if p in (".", "..") or _INVALID_PART.search(p) or p.rstrip(". ") != p or p.lower() in _RESERVED:
            raise ActionError(f"'{p}' is not an allowed folder name.")
    return Path(*parts)


def _drive_is_fixed(path: Path) -> bool:
    DRIVE_FIXED = 3
    drive = os.path.splitdrive(str(path))[0]
    if not drive or drive.startswith("\\\\"):
        return False
    return ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == DRIVE_FIXED


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]


class _SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]


def _recycle_bin_count(path: Path) -> int | None:
    """Number of items in the Recycle Bin of path's drive, or None if Windows won't say."""
    info = _SHQUERYRBINFO(cbSize=ctypes.sizeof(_SHQUERYRBINFO))
    drive = os.path.splitdrive(str(path))[0] + "\\"
    if ctypes.windll.shell32.SHQueryRecycleBinW(drive, ctypes.byref(info)) != 0:
        return None
    return info.i64NumItems


def _send_to_recycle_bin(path: Path) -> bool:
    """Send one file to the Recycle Bin. Returns True only if Windows' Recycle Bin
    item count went up, i.e. the file can be restored (code review finding,
    author, 2026-12-06: the file disappearing is not proof it's recoverable)."""
    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI, FOF_WANTNUKEWARNING = (
        3, 0x4, 0x10, 0x40, 0x400, 0x4000)
    before = _recycle_bin_count(path)
    op = _SHFILEOPSTRUCTW(hwnd=None, wFunc=FO_DELETE, pFrom=str(path) + "\0\0", pTo=None,
                          fFlags=FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI | FOF_WANTNUKEWARNING)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted:
        raise ActionError(f"Windows did not send the file to the Recycle Bin (code {rc}).")
    after = _recycle_bin_count(path)
    return before is not None and after is not None and after > before


class ActionManager:
    def __init__(self) -> None:
        self._pending: dict[str, PlannedAction] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------ step 1
    def plan(self, report: AnalysisReport, file_id: str, action: str, subfolder: str | None = None) -> PlannedAction:
        root = Path(report.request.authorized_root)
        rec = next((f for f in report.files if f.file_id == file_id), None)
        if rec is None:
            raise ActionError("That file is not part of this scan.")
        source = root / rec.rel_path
        self._check_identity(source, rec.size, rec.mtime_ns, root)

        destination = None
        if action == "move":
            sub = clean_subfolder(subfolder or "")
            dest_dir = root / sub
            destination = dest_dir / source.name
            if not _within(destination, root):
                raise ActionError("Moves must stay inside the scanned folder.")
            if destination == source:
                raise ActionError("The file is already in that folder.")
            if os.path.lexists(destination):
                raise ActionError(f"A file named '{source.name}' already exists there; nothing will be overwritten.")
            self._check_dir_chain(dest_dir, root)
        elif action == "recycle":
            if not _drive_is_fixed(source):
                raise ActionError("Recycle Bin actions are only allowed on fixed local drives.")
        else:
            raise ActionError(f"Unknown action '{action}'.")

        planned = PlannedAction(token=secrets.token_urlsafe(24), report_id=report.report_id, file_id=file_id,
                                action=action, root=root, source=source, destination=destination, size=rec.size,
                                mtime_ns=rec.mtime_ns, content_hash=_hash(source), created=time.monotonic())
        with self._lock:
            self._expire()
            self._pending[planned.token] = planned
        return planned

    # ------------------------------------------------------------ step 2
    def execute(self, token: str, store) -> dict:
        with self._lock:
            self._expire()
            planned = self._pending.pop(token, None)  # single use
        if planned is None:
            raise ActionError("This confirmation expired or was already used. Choose the action again.")
        try:
            self._check_identity(planned.source, planned.size, planned.mtime_ns, planned.root)
            if _hash(planned.source) != planned.content_hash:
                raise ActionError("The file's contents changed since you chose this action.")
            if planned.action == "move":
                if os.path.lexists(planned.destination):
                    raise ActionError("A file now exists at the destination; nothing was overwritten.")
                self._check_dir_chain(planned.destination.parent, planned.root)
                planned.destination.parent.mkdir(parents=True, exist_ok=True)
                os.rename(planned.source, planned.destination)  # same volume; fails rather than overwrite
            else:
                recoverable = _send_to_recycle_bin(planned.source)
                if os.path.lexists(planned.source):
                    raise ActionError("The file is still there; the Recycle Bin operation did not complete.")
        except (ActionError, OSError) as e:
            store.log_action(planned.report_id, planned.file_id, planned.action, str(planned.source),
                             str(planned.destination) if planned.destination else None,
                             planned.content_hash, "failed", str(e))
            raise ActionError(str(e)) from e
        detail = None
        if planned.action == "recycle" and not recoverable:
            detail = "Windows removed the file, but WOOA could not confirm it is in the Recycle Bin"
        action_id = store.log_action(planned.report_id, planned.file_id, planned.action, str(planned.source),
                                     str(planned.destination) if planned.destination else "Recycle Bin",
                                     planned.content_hash, "done", detail)
        result = {"action_id": action_id, **planned.describe(), "outcome": "done"}
        if detail:
            result["warning"] = detail + ". Check the Recycle Bin before emptying it."
        return result

    # ------------------------------------------------------------ undo
    def undo(self, action_id: str, store) -> dict:
        act = store.get_action(action_id)
        if not act or act["action"] != "move" or act["outcome"] != "done":
            raise ActionError("Only completed moves can be undone (restore recycled files from the Recycle Bin).")
        if any(a["action"] == "undo" and a["detail"] == action_id and a["outcome"] == "done"
               for a in store.actions_for(act["report_id"])):
            raise ActionError("That move was already undone.")
        moved, original = Path(act["destination"]), Path(act["source"])
        try:
            # Code review finding (author, 2026-12-06): Undo must keep the same
            # boundaries as Move - both paths inside the scanned folder, and no
            # links or files in the folder chain on either side.
            root = Path(store.load_report(act["report_id"]).request.authorized_root)
            for p in (moved, original):
                if not _within(p, root) or not _within(p.parent.resolve(), root):
                    raise ActionError("Undo must stay inside the scanned folder; undo refused.")
            self._check_dir_chain(moved.parent, root)
            self._check_dir_chain(original.parent, root)
            st = os.stat(moved, follow_symlinks=False)
            if is_reparse_point(st) or _hash(moved) != act["content_hash"]:
                raise ActionError("The moved file changed since the move; undo refused.")
            if os.path.lexists(original):
                raise ActionError("Something now exists at the original location; nothing was overwritten.")
            original.parent.mkdir(parents=True, exist_ok=True)
            self._check_dir_chain(original.parent, root)  # again, now that the folders exist
            os.rename(moved, original)
        except (ActionError, OSError) as e:
            store.log_action(act["report_id"], act["file_id"], "undo", str(moved), str(original),
                             act["content_hash"], "failed", action_id)
            raise ActionError(str(e)) from e
        undo_id = store.log_action(act["report_id"], act["file_id"], "undo", str(moved), str(original),
                                   act["content_hash"], "done", action_id)
        return {"action_id": undo_id, "outcome": "done", "restored_to": str(original)}

    # ------------------------------------------------------------ checks
    @staticmethod
    def _check_identity(path: Path, size: int, mtime_ns: int, root: Path | None) -> None:
        try:
            st = os.stat(path, follow_symlinks=False)
        except FileNotFoundError:
            raise ActionError("The file is no longer there. Run a new scan.")
        except OSError as e:
            raise ActionError(f"Cannot check the file: {e.strerror}")
        if is_reparse_point(st):
            raise ActionError("The file is now a link; actions are refused.")
        if st.st_size != size or st.st_mtime_ns != mtime_ns:
            raise ActionError("The file changed since the scan. Run a new scan first.")
        if root is not None and not _within(path.resolve(), root):
            raise ActionError("The file resolves outside the scanned folder.")

    @staticmethod
    def _check_dir_chain(dest_dir: Path, root: Path) -> None:
        """Existing folders on the way to dest_dir must be real folders inside root."""
        p = dest_dir
        while p != root and _within(p, root):
            if os.path.lexists(p):
                st = os.stat(p, follow_symlinks=False)
                if is_reparse_point(st) or not os.path.isdir(p):
                    raise ActionError(f"'{p.name}' is a link or a file, not a folder.")
                if not _within(p.resolve(), root):
                    raise ActionError("Destination resolves outside the scanned folder.")
            p = p.parent

    def _expire(self) -> None:
        now = time.monotonic()
        for t in [t for t, p in self._pending.items() if now - p.created > TOKEN_TTL_S]:
            del self._pending[t]
