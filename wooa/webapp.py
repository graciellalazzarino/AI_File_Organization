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
import stat
import subprocess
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


def build_view(store: Store, report_id: str) -> dict:
    report = store.load_report(report_id)
    root = report.request.authorized_root
    recs = report.recommendations
    rec_dump = lambda r: json.loads(r.model_dump_json())  # noqa: E731

    path_of = {f.file_id: f.rel_path for f in report.files}
    dup_of: dict[str, dict] = {}
    for g in report.duplicate_groups:
        rec = next((r for r in recs if r.id == f"dup-{g.group_id}"), None)
        for fid in g.file_ids:
            dup_of[fid] = {"group_id": g.group_id, "others": [path_of[o] for o in g.file_ids if o != fid],
                           "rec": rec_dump(rec) if rec else None}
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

    sections: dict[str, list] = {name: [] for name, _ in TYPE_GROUPS}
    sections["Other"] = []
    for f in report.files:
        st = state.get(f.file_id, {"status": "present", "current": str(Path(root) / f.rel_path), "action_id": None})
        sections[file_type(f.rel_path)].append({
            "file_id": f.file_id, "rel_path": f.rel_path, "name": Path(f.rel_path).name,
            "folder": str(Path(f.rel_path).parent).replace("\\", "/"), "size": f.size, "mtime_ns": f.mtime_ns,
            "read_status": f.read_status, "duplicate": dup_of.get(f.file_id), "category": cat_of.get(f.file_id),
            "problems": problems.get(f.file_id, []), "flag": flags.get(f.rel_path), **st,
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
                   "duplicate_groups": len(report.duplicate_groups)},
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


def serve(port: int = 8765, store_path: Path | None = None, model: str = ai.DEFAULT_MODEL,
          endpoint: str = ai.DEFAULT_ENDPOINT, open_browser: bool = True) -> None:
    app = AppState(store_path, model, endpoint)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, port))
    url = f"http://127.0.0.1:{port}/"
    print(f"WOOA is running at {url}  (this computer only). Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
