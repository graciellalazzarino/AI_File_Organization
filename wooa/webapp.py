"""Local web interface (C1 as a webpage). Standard library only.

Security model for a local server that can move files:
- Binds to 127.0.0.1 only (no other device can connect yet).
- Rejects requests whose Host header is not this server (blocks DNS rebinding).
- Every /api/ call must send the per-launch secret token embedded in the page
  (X-WOOA-Token). Other websites open in the browser cannot read it, and a
  custom header forces a CORS preflight that this server never approves.
- POSTs must be JSON and, if an Origin header is present, from this server.
- File changes go only through wooa/actions.py (plan -> explicit confirm -> execute).
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import stat
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__, ai, pipeline
from .actions import ActionError, ActionManager
from .models import ScanLimits, ScanRequest, new_id
from .scope import ScopeRejected, build_preview, is_reparse_point, validate_root
from .store import NotFound, RevisionConflict, Store

WEB_DIR = Path(__file__).resolve().parent / "web"
STATIC_FILES = {"/logo.png": "image/png", "/favicon.png": "image/png"}
DEFAULT_CATEGORIES = ["coursework", "finance", "personal", "work", "reference"]
HIDDEN_OR_SYSTEM = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 2) | getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 4)

TYPE_GROUPS = [
    ("Documents", {".pdf", ".docx", ".doc", ".txt", ".md", ".rtf", ".odt", ".xlsx", ".xls", ".csv", ".pptx", ".ppt"}),
    ("Images", {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".svg", ".tif", ".tiff"}),
    ("Video", {".mp4", ".mov", ".avi", ".mkv", ".wmv", ".webm"}),
    ("Audio", {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg"}),
    ("Archives", {".zip", ".rar", ".7z", ".tar", ".gz"}),
    ("Installers & programs", {".exe", ".msi", ".bat", ".cmd", ".ps1", ".appx", ".msix"}),
    ("Code & data", {".py", ".js", ".ts", ".html", ".css", ".java", ".c", ".cpp", ".h", ".json", ".xml", ".ipynb", ".m"}),
]


def file_type(rel_path: str) -> str:
    ext = Path(rel_path).suffix.lower()
    for name, exts in TYPE_GROUPS:
        if ext in exts:
            return name
    return "Other"


class AppState:
    def __init__(self, store_path: Path | None, model: str, endpoint: str):
        self.store_path = store_path
        self.model = model
        self.endpoint = endpoint
        self.token = secrets.token_urlsafe(32)
        self.previews: dict[str, dict] = {}
        self.jobs: dict[str, dict] = {}
        self.scan_lock = threading.Lock()
        self.actions = ActionManager()

    def store(self) -> Store:
        return Store(self.store_path)  # one connection per request/thread


# ------------------------------------------------------------------ helpers
def quick_folders() -> list[dict]:
    home = Path.home()
    onedrive = os.environ.get("OneDrive")
    out = []
    for name in ("Downloads", "Documents", "Desktop", "Pictures", "Videos", "Music"):
        for base, cloud in ((home, False), (Path(onedrive), True) if onedrive else (None, None)):
            if base is None:
                continue
            p = base / name
            if p.is_dir():
                out.append({"name": name, "path": str(p), "cloud": cloud})
    return out


def browse(path: str | None) -> dict:
    if not path:
        drives = [f"{d}:\\" for d in "CDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.isdir(f"{d}:\\")]
        return {"path": None, "parent": None, "dirs": [str(Path.home()), *drives], "absolute": True,
                "scannable": False, "reason": "Choose a starting place."}
    p = Path(path)
    if not p.is_absolute() or not p.is_dir():
        raise ValueError("That folder does not exist.")
    dirs = []
    try:
        for e in sorted(os.scandir(p), key=lambda e: e.name.lower()):
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode) and not is_reparse_point(st) and \
                    not (getattr(st, "st_file_attributes", 0) & HIDDEN_OR_SYSTEM) and not e.name.startswith("."):
                dirs.append(e.name)
    except PermissionError:
        pass
    try:
        validate_root(str(p), allow_cloud_synced=True)
        scannable, reason = True, ""
    except ScopeRejected as e:
        scannable, reason = False, str(e)
    parent = str(p.parent) if p.parent != p else None
    return {"path": str(p), "parent": parent, "dirs": dirs, "absolute": False,
            "scannable": scannable, "reason": reason}


# Opens the normal Windows "Select Folder" window on THIS computer. Runs in a
# child process so the Tk window can't interfere with the server. It only
# returns a path; choosing a folder never changes anything.
#
# Windows won't let a background program (this server) put a window in front
# of the browser you're using, so a plain dialog opens hidden behind it. A
# helper thread therefore pins the dialog "always on top" (allowed for any
# program) and asks for focus.
_PICKER_SCRIPT = r'''
import ctypes, os, sys, threading, time, tkinter as tk
from ctypes import wintypes
from tkinter import filedialog
TITLE = sys.argv[2]
u = ctypes.windll.user32
u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
u.GetForegroundWindow.restype = wintypes.HWND
u.FindWindowW.restype = wintypes.HWND
HWND_TOPMOST = wintypes.HWND(-1)

def find_dialog():
    found = []
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _):
        pid = wintypes.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value == os.getpid() and u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h); b = ctypes.create_unicode_buffer(n + 1); u.GetWindowTextW(h, b, n + 1)
            if b.value == TITLE:
                found.append(h)
        return True
    u.EnumWindows(cb, 0)
    return found[0] if found else None

def bring_to_front():
    for _ in range(100):  # up to ~10 s for the dialog to appear
        h = find_dialog()
        if h:
            u.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)  # always on top, no move/size, show
            fg_tid = u.GetWindowThreadProcessId(u.GetForegroundWindow(), None)
            my_tid = u.GetWindowThreadProcessId(h, None)
            u.AttachThreadInput(fg_tid, my_tid, True)
            u.SetForegroundWindow(h); u.BringWindowToTop(h)
            u.AttachThreadInput(fg_tid, my_tid, False)
            return
        time.sleep(0.1)

threading.Thread(target=bring_to_front, daemon=True).start()
root = tk.Tk(); root.withdraw(); root.attributes("-topmost", True)
initial = sys.argv[1] if sys.argv[1] and os.path.isdir(sys.argv[1]) else os.path.expanduser("~")
p = filedialog.askdirectory(initialdir=initial, title=TITLE, mustexist=True, parent=root)
print(p or "")
'''
_RAISE_SCRIPT = r'''
import ctypes, sys
from ctypes import wintypes
u = ctypes.windll.user32
u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
u.GetForegroundWindow.restype = wintypes.HWND
u.FindWindowW.restype = wintypes.HWND
HWND_TOPMOST = wintypes.HWND(-1)
h = u.FindWindowW(None, sys.argv[1])
if h:
    u.ShowWindow(h, 9); u.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040); u.SetForegroundWindow(h)
'''
_picker_lock = threading.Lock()
_picker_title: list[str] = []


class PickerBusy(ValueError):
    pass


def pick_folder(initial: str | None, title: str) -> str | None:
    if not _picker_lock.acquire(blocking=False):
        # Already open somewhere: bring it back in front instead of failing.
        if _picker_title:
            subprocess.run([sys.executable, "-c", _RAISE_SCRIPT, _picker_title[0]], timeout=10,
                           stdin=subprocess.DEVNULL, capture_output=True)
        raise PickerBusy("The folder window is already open. It's now in front of your browser.")
    _picker_title[:] = [title]
    try:
        r = subprocess.run([sys.executable, "-c", _PICKER_SCRIPT, initial or "", title],
                           capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None
    finally:
        _picker_title.clear()
        _picker_lock.release()
    p = r.stdout.strip()
    return str(Path(p)) if p else None


def _live_duplicates(report, path_of: dict[str, str], state: dict[str, dict]) -> dict[str, dict]:
    """Duplicate info per file, updated for files already sent to the Recycle Bin.

    A file stops being shown as a duplicate once all its twins are recycled.
    Moved twins still count (both copies still exist) and show their new place.
    """
    root = Path(report.request.authorized_root)
    where = lambda fid: (str(Path(state[fid]["current"]).relative_to(root)).replace("\\", "/")  # noqa: E731
                         if fid in state and state[fid]["status"] == "moved" else path_of[fid])
    out: dict[str, dict] = {}
    for g in report.duplicate_groups:
        alive = [f for f in g.file_ids if state.get(f, {}).get("status") != "recycled"]
        recycled = [f for f in g.file_ids if f not in alive]
        for fid in g.file_ids:
            others = [o for o in alive if o != fid]
            out[fid] = {"group_id": g.group_id, "others": [where(o) for o in others],
                        "recycled_twins": [path_of[o] for o in recycled if o != fid],
                        "active": fid in alive and bool(others)}
    return out


def build_view(store: Store, report_id: str) -> dict:
    report = store.load_report(report_id)
    root = report.request.authorized_root
    recs = report.recommendations
    rec_dump = lambda r: json.loads(r.model_dump_json())  # noqa: E731

    path_of = {f.file_id: f.rel_path for f in report.files}
    cat_of = {r.id[4:]: rec_dump(r) for r in recs if r.id.startswith("cat-")}
    problems: dict[str, list[str]] = {}
    for lim in report.limitations:
        if lim.source_ref in path_of:
            problems.setdefault(lim.source_ref, []).append(f"{lim.code}: {lim.message}")
    flags = {f["rel_path"]: f for f in store.current_flags(root)}

    state: dict[str, dict] = {}
    for a in store.actions_for(report.report_id):
        if a["outcome"] != "done":
            continue
        if a["action"] == "move":
            state[a["file_id"]] = {"status": "moved", "current": a["destination"], "action_id": a["action_id"]}
        elif a["action"] == "recycle":
            state[a["file_id"]] = {"status": "recycled", "current": None, "action_id": a["action_id"]}
        elif a["action"] == "undo":
            state[a["file_id"]] = {"status": "present", "current": a["destination"], "action_id": None}
    dup_of = _live_duplicates(report, path_of, state)
    ai_rejected = {(j.candidate or {}).get("file_id") for j in report.rejections}
    truncated = {e.file_id for e in report.evidence if e.truncated}

    sections: dict[str, list] = {name: [] for name, _ in TYPE_GROUPS}
    sections["Other"] = []
    for f in report.files:
        st = state.get(f.file_id, {"status": "present", "current": str(Path(root) / f.rel_path), "action_id": None})
        sections[file_type(f.rel_path)].append({
            "file_id": f.file_id, "rel_path": f.rel_path, "name": Path(f.rel_path).name,
            "folder": str(Path(f.rel_path).parent).replace("\\", "/"), "size": f.size, "mtime_ns": f.mtime_ns,
            "read_status": f.read_status, "duplicate": dup_of.get(f.file_id), "category": cat_of.get(f.file_id),
            "problems": problems.get(f.file_id, []), "flag": flags.get(f.rel_path),
            "ai_rejected": f.file_id in ai_rejected, "empty": f.size == 0,
            "truncated": f.file_id in truncated, **st,
        })

    snap = report.snapshot
    memory = None
    if snap:
        memory = {"total_ram": snap.total_ram, "used": snap.system_used_memory, "sample_time": snap.sample_time.isoformat(),
                  "metric": snap.memory_metric_name, "count": len(snap.processes),
                  "processes": [rec_dump(r) for r in recs if r.kind == "process_review"]}
    return {
        "report": {"report_id": report.report_id, "created_at": report.created_at.isoformat(), "root": root,
                   "job_status": report.job_status, "ai_status": report.ai_status, "timings": report.timings_s,
                   "duplicate_groups": len({d["group_id"] for d in dup_of.values() if d["active"]})},
        "categories": report.request.category_ids,
        "sections": [{"name": n, "files": fs} for n, fs in sections.items() if fs],
        "memory": memory,
        "rejections": [json.loads(r.model_dump_json()) for r in report.rejections],
        "limitations": [json.loads(l.model_dump_json()) for l in report.limitations],
        "exclusions": [json.loads(e.model_dump_json()) for e in report.scope.exclusions],
    }


# ------------------------------------------------------------------ handler
def make_handler(app: AppState, port: int):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://{h}" for h in allowed_hosts}

    class Handler(BaseHTTPRequestHandler):
        server_version = f"WOOA/{__version__}"

        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        # ---------------------------------------------------------- plumbing
        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                             "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj, default=str).encode("utf-8"), "application/json")

        def _guard(self, api: bool) -> bool:
            if self.headers.get("Host") not in allowed_hosts:
                self._json(403, {"error": "Unexpected Host header."})
                return False
            origin = self.headers.get("Origin")
            if origin and origin not in allowed_origins:
                self._json(403, {"error": "Cross-origin request refused."})
                return False
            if api and not secrets.compare_digest(self.headers.get("X-WOOA-Token", ""), app.token):
                self._json(403, {"error": "Missing or wrong session token. Reload the page."})
                return False
            return True

        def _body(self) -> dict:
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                raise ValueError("Requests must be JSON.")
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_000_000:
                raise ValueError("Request too large.")
            data = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("Request must be a JSON object.")
            return data

        # ---------------------------------------------------------- routing
        def do_GET(self):
            url = urlparse(self.path)
            if url.path in ("/", "/index.html"):
                if not self._guard(api=False):
                    return
                html = (WEB_DIR / "index.html").read_text(encoding="utf-8").replace("__WOOA_TOKEN__", app.token)
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            if url.path in STATIC_FILES:  # fixed allow-list, no user-supplied paths
                if not self._guard(api=False):
                    return
                return self._send(200, (WEB_DIR / url.path.lstrip("/")).read_bytes(), STATIC_FILES[url.path])
            if not url.path.startswith("/api/"):
                return self._json(404, {"error": "Not found"})
            if not self._guard(api=True):
                return
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            self._dispatch("GET", url.path, q)

        def do_POST(self):
            url = urlparse(self.path)
            if not url.path.startswith("/api/") or not self._guard(api=True):
                if url.path.startswith("/api/"):
                    return
                return self._json(404, {"error": "Not found"})
            try:
                body = self._body()
            except (ValueError, json.JSONDecodeError) as e:
                return self._json(400, {"error": str(e)})
            self._dispatch("POST", url.path, body)

        def _dispatch(self, method: str, path: str, data: dict):
            route = ROUTES.get((method, path))
            if route is None:
                return self._json(404, {"error": "Unknown endpoint"})
            try:
                code, obj = route(data)
            except (ActionError, ScopeRejected, ValueError, NotFound) as e:
                code, obj = 400, {"error": str(e)}
            except RevisionConflict as e:
                code, obj = 409, {"error": str(e)}
            except Exception as e:  # pragma: no cover - surfaced to the page
                traceback.print_exc()
                code, obj = 500, {"error": f"Internal error: {type(e).__name__}: {e}"}
            self._json(code, obj)

    # -------------------------------------------------------------- routes
    def r_status(_):
        gate = ai.OllamaClient(app.endpoint, app.model).gate(ScanLimits())
        return 200, {"version": __version__, "ai_ok": gate.ok, "ai_reason": gate.reason, "model": app.model,
                     "default_categories": DEFAULT_CATEGORIES}

    def r_quick(_):
        return 200, {"folders": quick_folders()}

    def r_browse(q):
        return 200, browse(q.get("path"))

    def r_pick(d):
        """Open the Windows folder picker. mode=scan picks a scan folder;
        mode=move picks a destination that must be inside the scanned folder."""
        if d.get("mode") == "move":
            s = app.store()
            try:
                root = Path(s.load_report(d["report_id"]).request.authorized_root)
            finally:
                s.close()
            picked = pick_folder(str(root), "Choose where to move the file (inside the scanned folder)")
            if not picked:
                return 200, {"path": None}
            p = Path(picked).resolve()
            if p == root:
                raise ValueError("Pick or create a subfolder inside the scanned folder.")
            if not p.is_relative_to(root):
                raise ValueError(f"Pick a folder inside {root}. Files can only be moved within the scanned folder.")
            return 200, {"path": str(p), "subfolder": p.relative_to(root).as_posix()}
        picked = pick_folder(str(d.get("initial") or Path.home()), "Choose a folder to scan")
        return 200, {"path": picked}

    def r_preview(d):
        root = validate_root(str(d.get("folder", "")), allow_cloud_synced=bool(d.get("allow_cloud")))
        preview, planned = build_preview(root, ScanLimits(), include_processes=bool(d.get("include_processes", True)))
        pid = new_id("prev")
        app.previews[pid] = {"root": root, "preview": preview, "planned": planned, "ts": time.time()}
        return 200, {"preview_id": pid, "root": str(root), "file_count": len(preview.files),
                     "total_bytes": preview.total_bytes, "sample": preview.files[:20],
                     "exclusions": [json.loads(e.model_dump_json()) for e in preview.exclusions[:50]],
                     "exclusion_count": len(preview.exclusions), "limit_notice": preview.limit_notice}

    def r_scan(d):
        prev = app.previews.pop(str(d.get("preview_id")), None)
        if prev is None or time.time() - prev["ts"] > 1800:
            raise ValueError("That preview expired. Preview the folder again.")
        if not app.scan_lock.acquire(blocking=False):
            raise ValueError("A scan is already running.")
        cats = [c.strip() for c in str(d.get("categories") or ",".join(DEFAULT_CATEGORIES)).split(",") if c.strip()]
        include_processes = bool(d.get("include_processes", True))
        use_ai = bool(d.get("use_ai", True))
        job_id = new_id("job")
        job = {"status": "running", "log": ["Scope confirmed: " + str(prev["root"])], "report_id": None, "error": None}
        app.jobs[job_id] = job

        def work():
            try:
                req = ScanRequest(authorized_root=str(prev["root"]), include_processes=include_processes,
                                  category_ids=cats, limits=ScanLimits())
                prev["preview"].include_processes = include_processes
                report = pipeline.run(req, prev["preview"], prev["planned"], use_ai=use_ai,
                                      model=app.model, endpoint=app.endpoint, log=job["log"].append)
                s = app.store()
                s.save_report(report)
                s.close()
                job["report_id"] = report.report_id
                job["log"].append(f"Finished: status {report.job_status}")
                job["status"] = "done"
            except Exception as e:
                traceback.print_exc()
                job["status"], job["error"] = "error", f"{type(e).__name__}: {e}"
            finally:
                app.scan_lock.release()

        threading.Thread(target=work, daemon=True).start()
        return 200, {"job_id": job_id}

    def r_job(q):
        job = app.jobs.get(q.get("id", ""))
        if not job:
            raise NotFound("Unknown job")
        return 200, job

    def with_store(fn):
        def wrapper(d):
            s = app.store()
            try:
                return fn(s, d)
            finally:
                s.close()
        return wrapper

    @with_store
    def r_reports(s, _):
        return 200, {"reports": s.list_reports()}

    @with_store
    def r_report(s, q):
        return 200, build_view(s, q.get("id") or "latest")

    @with_store
    def r_review(s, d):
        decision = {"accept": "accepted", "reject": "rejected", "defer": "deferred", "correct": "corrected"}.get(d.get("decision"))
        if not decision:
            raise ValueError("Unknown decision.")
        correction = None
        if decision == "corrected":
            cat = str(d.get("category") or "").strip()
            if not cat:
                raise ValueError("Choose a category.")
            correction = {"category": cat}
        rec = s.review(d["report_id"], d["rec_id"], decision, int(d["revision"]), correction)
        return 200, {"review_status": rec.review_status, "revision": rec.revision}

    @with_store
    def r_flag(s, d):
        report = s.load_report(d["report_id"])
        rel = next((f.rel_path for f in report.files if f.file_id == d["file_id"]), None)
        if rel is None:
            raise NotFound("File not in this scan.")
        note = (str(d.get("note") or "").strip() or None)
        if note and len(note) > 500:
            raise ValueError("Keep the note under 500 characters.")
        s.set_flag(report.request.authorized_root, rel, bool(d.get("flagged")), note)
        return 200, {"ok": True}

    @with_store
    def r_flags(s, _):
        return 200, {"flags": s.current_flags()}

    @with_store
    def r_plan(s, d):
        report = s.load_report(d["report_id"])
        planned = app.actions.plan(report, d["file_id"], d.get("action"), d.get("subfolder"))
        return 200, planned.describe()

    @with_store
    def r_execute(s, d):
        return 200, app.actions.execute(str(d.get("token")), s)

    @with_store
    def r_undo(s, d):
        return 200, app.actions.undo(str(d.get("action_id")), s)

    @with_store
    def r_open(s, d):
        report = s.load_report(d["report_id"])
        rec = next((f for f in report.files if f.file_id == d["file_id"]), None)
        if rec is None:
            raise NotFound("File not in this scan.")
        current = str(d.get("current") or "")
        path = Path(report.request.authorized_root) / rec.rel_path
        root = Path(report.request.authorized_root)
        if current:
            cp = Path(current)
            if cp.is_relative_to(root):
                path = cp
        if path.exists():
            subprocess.Popen(f'explorer /select,"{path}"')
        else:
            subprocess.Popen(["explorer", str(path.parent if path.parent.exists() else root)])
        return 200, {"ok": True}

    ROUTES = {
        ("GET", "/api/status"): r_status,
        ("GET", "/api/quick-folders"): r_quick,
        ("GET", "/api/browse"): r_browse,
        ("POST", "/api/pick-folder"): r_pick,
        ("POST", "/api/preview"): r_preview,
        ("POST", "/api/scan"): r_scan,
        ("GET", "/api/job"): r_job,
        ("GET", "/api/reports"): r_reports,
        ("GET", "/api/report"): r_report,
        ("POST", "/api/review"): r_review,
        ("POST", "/api/flag"): r_flag,
        ("GET", "/api/flags"): r_flags,
        ("POST", "/api/actions/plan"): r_plan,
        ("POST", "/api/actions/execute"): r_execute,
        ("POST", "/api/actions/undo"): r_undo,
        ("POST", "/api/open-location"): r_open,
    }
    return Handler


class _ExclusiveServer(ThreadingHTTPServer):
    """Refuses to share the port. Python's default (SO_REUSEADDR) lets a second
    copy bind the same port on Windows, so an old server keeps answering."""
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(port: int = 8765, store_path: Path | None = None, model: str = ai.DEFAULT_MODEL,
          endpoint: str = ai.DEFAULT_ENDPOINT, open_browser: bool = True) -> None:
    app = AppState(store_path, model, endpoint)
    url = f"http://127.0.0.1:{port}/"
    try:
        server = _ExclusiveServer(("127.0.0.1", port), make_handler(app, port))
    except OSError:
        print(f"WOOA is already running at {url}\n"
              "Stop that copy first (press Ctrl+C in its terminal), then run this command again.")
        return
    print(f"WOOA is running at {url}  (this computer only). Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
