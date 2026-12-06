"""C8 evidence store and exporter (SQLite, local only).

- Review events are append-only (enforced by SQLite triggers); current status
  is derived by replaying them (NFR-12).
- A correction creates a new pending revision; the old decision stays in history.
- Document text WOOA read is stored with the report and included in the
  export (design change 2026-12-06, FR-08).
- Export writes a temp file and atomically replaces the destination.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from pathlib import Path

from .models import AnalysisReport, Recommendation, ReviewEvent, new_id, utc_now


class RevisionConflict(Exception):
    pass


class NotFound(Exception):
    pass


def default_db_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "WOOA" / "wooa.db"


SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    report_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recommendations (
    report_id TEXT NOT NULL, rec_id TEXT NOT NULL, revision INTEGER NOT NULL, json TEXT NOT NULL,
    PRIMARY KEY (report_id, rec_id, revision));
CREATE TABLE IF NOT EXISTS review_events (
    event_id TEXT PRIMARY KEY, report_id TEXT NOT NULL, rec_id TEXT NOT NULL,
    expected_revision INTEGER NOT NULL, decision TEXT NOT NULL, correction TEXT, ts TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS review_events_no_update BEFORE UPDATE ON review_events
    BEGIN SELECT RAISE(ABORT, 'review history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS review_events_no_delete BEFORE DELETE ON review_events
    BEGIN SELECT RAISE(ABORT, 'review history is append-only'); END;

-- Flags: "this file needs your attention". Append-only; latest event wins.
CREATE TABLE IF NOT EXISTS flag_events (
    event_id TEXT PRIMARY KEY, root TEXT NOT NULL, rel_path TEXT NOT NULL,
    flagged INTEGER NOT NULL, note TEXT, ts TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS flag_events_no_update BEFORE UPDATE ON flag_events
    BEGIN SELECT RAISE(ABORT, 'flag history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS flag_events_no_delete BEFORE DELETE ON flag_events
    BEGIN SELECT RAISE(ABORT, 'flag history is append-only'); END;

-- Audit log of every user-confirmed file action (move / recycle / undo).
CREATE TABLE IF NOT EXISTS file_actions (
    action_id TEXT PRIMARY KEY, report_id TEXT NOT NULL, file_id TEXT NOT NULL,
    action TEXT NOT NULL, source TEXT NOT NULL, destination TEXT,
    content_hash TEXT, outcome TEXT NOT NULL, detail TEXT, ts TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS file_actions_no_update BEFORE UPDATE ON file_actions
    BEGIN SELECT RAISE(ABORT, 'action log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS file_actions_no_delete BEFORE DELETE ON file_actions
    BEGIN SELECT RAISE(ABORT, 'action log is append-only'); END;
"""


class Store:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else default_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=10)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # ---------------------------------------------------------------- reports
    def save_report(self, report: AnalysisReport) -> None:
        with self.db:
            self.db.execute("INSERT INTO reports VALUES (?, ?, ?)",
                            (report.report_id, report.created_at.isoformat(), report.model_dump_json()))
            for r in report.recommendations:
                self.db.execute("INSERT INTO recommendations VALUES (?, ?, ?, ?)",
                                (report.report_id, r.id, r.revision, r.model_dump_json()))

    def resolve_id(self, report_id: str) -> str:
        if report_id == "latest":
            row = self.db.execute("SELECT report_id FROM reports ORDER BY created_at DESC LIMIT 1").fetchone()
        else:
            row = self.db.execute("SELECT report_id FROM reports WHERE report_id = ?", (report_id,)).fetchone()
        if not row:
            raise NotFound(f"No report '{report_id}' in {self.path}")
        return row[0]

    def load_report(self, report_id: str) -> AnalysisReport:
        rid = self.resolve_id(report_id)
        row = self.db.execute("SELECT json FROM reports WHERE report_id = ?", (rid,)).fetchone()
        report = AnalysisReport.model_validate_json(row[0])
        report.recommendations = self.current_recommendations(rid)
        return report

    # -------------------------------------------------------- recommendations
    def _events(self, report_id: str, rec_id: str | None = None) -> list[ReviewEvent]:
        sql = "SELECT event_id, report_id, rec_id, expected_revision, decision, correction, ts FROM review_events WHERE report_id = ?"
        args: list = [report_id]
        if rec_id:
            sql += " AND rec_id = ?"
            args.append(rec_id)
        sql += " ORDER BY ts, rowid"
        return [ReviewEvent(event_id=e, report_id=r, recommendation_id=rec, expected_revision=rev,
                            decision=d, correction=json.loads(c) if c else None, timestamp=ts)
                for e, r, rec, rev, d, c, ts in self.db.execute(sql, args)]

    def current_recommendations(self, report_id: str) -> list[Recommendation]:
        rows = self.db.execute(
            "SELECT rec_id, MAX(revision), json FROM recommendations WHERE report_id = ? GROUP BY rec_id",
            (report_id,)).fetchall()
        latest = {}
        for rec_id, rev, _ in rows:
            j = self.db.execute("SELECT json FROM recommendations WHERE report_id=? AND rec_id=? AND revision=?",
                                (report_id, rec_id, rev)).fetchone()[0]
            latest[rec_id] = Recommendation.model_validate_json(j)
        # Replay events: last decision on the current revision is the status.
        for ev in self._events(report_id):
            r = latest.get(ev.recommendation_id)
            if r and ev.expected_revision == r.revision and ev.decision != "corrected":
                r.review_status = ev.decision
        return sorted(latest.values(), key=lambda r: (r.priority, r.id))

    def review(self, report_id: str, rec_id: str, decision: str, expected_revision: int,
               correction: dict | None = None) -> Recommendation:
        """Record a decision. NEVER performs any action on files or processes."""
        rid = self.resolve_id(report_id)
        current = {r.id: r for r in self.current_recommendations(rid)}
        if rec_id not in current:
            raise NotFound(f"No recommendation '{rec_id}' in report {rid}")
        rec = current[rec_id]
        if rec.revision != expected_revision:
            raise RevisionConflict(f"REVISION_CONFLICT: '{rec_id}' is at revision {rec.revision}, "
                                   f"not {expected_revision}. Run 'show' again and re-review.")
        event = ReviewEvent(report_id=rid, recommendation_id=rec_id, expected_revision=expected_revision,
                            decision=decision, correction=correction)
        with self.db:
            self.db.execute("INSERT INTO review_events VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (event.event_id, rid, rec_id, expected_revision, decision,
                             json.dumps(correction) if correction else None, event.timestamp.isoformat()))
            if decision == "corrected":
                revised = rec.model_copy(update={
                    "revision": rec.revision + 1,
                    "review_status": "pending_review",
                    "kind": "category_placement",
                    "proposed_category": correction["category"],
                    "title": f"User-corrected category '{correction['category']}'",
                    "rationale": f"User correction of revision {rec.revision}. Earlier: {rec.rationale}",
                    "uncertainty": "low",
                    "method": "user correction",
                    "from_model": False,
                })
                self.db.execute("INSERT INTO recommendations VALUES (?, ?, ?, ?)",
                                (rid, rec_id, revised.revision, revised.model_dump_json()))
                # Design change (author, 2026-12-06): a category the user sets themself
                # counts as accepted - it's recorded as a second, append-only event.
                accept = ReviewEvent(report_id=rid, recommendation_id=rec_id,
                                     expected_revision=revised.revision, decision="accepted")
                self.db.execute("INSERT INTO review_events VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (accept.event_id, rid, rec_id, revised.revision, "accepted", None,
                                 accept.timestamp.isoformat()))
                revised.review_status = "accepted"
                return revised
        rec.review_status = decision
        return rec

    def history(self, report_id: str, rec_id: str) -> tuple[list[Recommendation], list[ReviewEvent]]:
        rid = self.resolve_id(report_id)
        revs = [Recommendation.model_validate_json(j) for (j,) in self.db.execute(
            "SELECT json FROM recommendations WHERE report_id=? AND rec_id=? ORDER BY revision", (rid, rec_id))]
        return revs, self._events(rid, rec_id)

    # ------------------------------------------------------------------ flags
    def set_flag(self, root: str, rel_path: str, flagged: bool, note: str | None) -> None:
        with self.db:
            self.db.execute("INSERT INTO flag_events VALUES (?, ?, ?, ?, ?, ?)",
                            (new_id("flag"), root, rel_path, int(flagged), note, utc_now().isoformat()))

    def current_flags(self, root: str | None = None) -> list[dict]:
        """Files whose latest flag event is 'flagged'."""
        sql = "SELECT root, rel_path, flagged, note, ts FROM flag_events"
        args: list = []
        if root:
            sql += " WHERE root = ?"
            args.append(root)
        latest: dict[tuple, dict] = {}
        for r, p, f, n, ts in self.db.execute(sql + " ORDER BY ts, rowid", args):
            latest[(r, p)] = {"root": r, "rel_path": p, "flagged": bool(f), "note": n, "ts": ts}
        return [v for v in latest.values() if v["flagged"]]

    # ---------------------------------------------------------- file actions
    def log_action(self, report_id: str, file_id: str, action: str, source: str, destination: str | None,
                   content_hash: str | None, outcome: str, detail: str | None = None) -> str:
        action_id = new_id("act")
        with self.db:
            self.db.execute("INSERT INTO file_actions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (action_id, report_id, file_id, action, source, destination, content_hash,
                             outcome, detail, utc_now().isoformat()))
        return action_id

    def actions_for(self, report_id: str) -> list[dict]:
        cols = ["action_id", "report_id", "file_id", "action", "source", "destination",
                "content_hash", "outcome", "detail", "ts"]
        rows = self.db.execute("SELECT * FROM file_actions WHERE report_id = ? ORDER BY ts, rowid", (report_id,))
        return [dict(zip(cols, r)) for r in rows]

    def get_action(self, action_id: str) -> dict | None:
        cols = ["action_id", "report_id", "file_id", "action", "source", "destination",
                "content_hash", "outcome", "detail", "ts"]
        row = self.db.execute("SELECT * FROM file_actions WHERE action_id = ?", (action_id,)).fetchone()
        return dict(zip(cols, row)) if row else None

    def list_reports(self, limit: int = 20) -> list[dict]:
        out = []
        for rid, created, j in self.db.execute(
                "SELECT report_id, created_at, json FROM reports ORDER BY created_at DESC LIMIT ?", (limit,)):
            data = json.loads(j)
            out.append({"report_id": rid, "created_at": created, "root": data["request"]["authorized_root"],
                        "job_status": data["job_status"], "files": len(data.get("files", []))})
        return out

    # ----------------------------------------------------------------- export
    def export(self, report_id: str, dest: Path, redact_paths: bool = False) -> Path:
        report = self.load_report(report_id)
        data = json.loads(report.model_dump_json())  # includes the document text WOOA read
        data["review_history"] = [json.loads(e.model_dump_json()) for e in self._events(report.report_id)]
        data["export_note"] = ("Full record of the scan, including the text WOOA read from each document. "
                               "Share it only with people who may see those documents.")
        if redact_paths:
            root = data["scope"]["authorized_root"]
            data["scope"]["authorized_root"] = data["request"]["authorized_root"] = "<selected folder>"
            if data.get("snapshot"):
                for p in data["snapshot"]["processes"]:
                    if p.get("exe"):
                        p["exe"] = "<redacted>\\" + Path(p["exe"]).name
            text = json.dumps(data, indent=2, default=str).replace(json.dumps(root)[1:-1], "<selected folder>")
        else:
            text = json.dumps(data, indent=2, default=str)

        dest = Path(dest).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".wooa-export-", suffix=".tmp", dir=dest.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, dest)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        return dest
