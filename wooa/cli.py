"""C1 review and control surface (command line).

Measured facts and suggestions are always printed in separate sections.
No command in this CLI modifies analyzed files or processes.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, ai, pipeline
from .models import ScanLimits, ScanRequest
from .scope import ScopeRejected, build_preview, validate_root
from .store import NotFound, RevisionConflict, Store

DEFAULT_CATEGORIES = ["coursework", "finance", "personal", "work", "reference"]
MB = 1024 * 1024


def _mb(n):
    return "unavailable" if n is None else f"{n / MB:,.0f} MB"


def _rule(title: str) -> None:
    print(f"\n=== {title} " + "=" * max(0, 66 - len(title)))


def print_preview(preview, limits) -> None:
    _rule("SCOPE PREVIEW (nothing has been read yet)")
    print(f"Folder:            {preview.authorized_root}")
    print(f"Process snapshot:  {'yes (read-only)' if preview.include_processes else 'no'}")
    print(f"Files to read:     {len(preview.files)} ({preview.total_bytes / MB:,.1f} MB)")
    for f in preview.files[:15]:
        print(f"  - {f}")
    if len(preview.files) > 15:
        print(f"  ... and {len(preview.files) - 15} more")
    if preview.exclusions:
        print(f"Excluded:          {len(preview.exclusions)}")
        for ex in preview.exclusions[:15]:
            print(f"  x {ex.rel_path}: {ex.reason}")
    if preview.limit_notice:
        print(f"LIMIT: {preview.limit_notice}")


def print_report(report) -> None:
    _rule(f"REPORT {report.report_id}  status={report.job_status}")
    print(f"Created: {report.created_at:%Y-%m-%d %H:%M:%S} UTC   AI: {report.ai_status}")
    if report.timings_s:
        print("Timings: " + ", ".join(f"{k}={v:.2f}s" for k, v in report.timings_s.items()))

    _rule("MEASURED FACTS (deterministic, from Windows and file bytes)")
    s = report.snapshot
    if s:
        print(f"Sample time:      {s.sample_time:%Y-%m-%d %H:%M:%S} UTC")
        print(f"Installed RAM:    {_mb(s.total_ram)}")
        print(f"Memory in use:    {_mb(s.system_used_memory)}  ({s.system_memory_metric})")
        unknown_owner = sum(1 for p in s.processes if p.username is None)
        print(f"Processes:        {len(s.processes)} observed; owner unavailable for {unknown_owner}")
    print(f"Files inventoried: {len(report.files)}; duplicate groups (byte-verified): "
          f"{len(report.duplicate_groups)}; documents extracted: "
          f"{sum(1 for e in report.evidence if e.read_status == 'ok')}")

    _rule("RECOMMENDATIONS (review order; accepting never performs an action)")
    for r in report.recommendations:
        tag = "AI SUGGESTION" if r.from_model else "FACT-BASED"
        print(f"\n#{r.priority:<3} [{r.review_status}] {r.id}  (rev {r.revision}, {tag}, uncertainty {r.uncertainty})")
        print(f"     {r.title}")
        print(f"     Why: {r.rationale}")
        print(f"     Consequence: {r.likely_consequence}")
        print(f"     Evidence: {', '.join(r.source_refs) or '-'} | method: {r.method}")

    if report.rejections:
        _rule("REJECTED MODEL CANDIDATES (logged, not shown as suggestions)")
        for rj in report.rejections:
            print(f"  - {rj.candidate.get('file_id')}: {rj.reason}")
    if report.limitations:
        _rule("LIMITATIONS")
        for lim in report.limitations[:40]:
            print(f"  - {lim.code}: {lim.message}" + (f" [{lim.source_ref}]" if lim.source_ref else ""))
        if len(report.limitations) > 40:
            print(f"  ... {len(report.limitations) - 40} more (see export)")


# ---------------------------------------------------------------- commands
def cmd_scan(args) -> int:
    limits = ScanLimits()
    try:
        root = validate_root(args.folder, allow_cloud_synced=args.allow_cloud_synced)
    except ScopeRejected as e:
        print(f"SCOPE REJECTED: {e}", file=sys.stderr)
        return 2
    preview, planned = build_preview(root, limits, include_processes=not args.no_processes)
    print_preview(preview, limits)
    if not args.yes:
        answer = input("\nProceed with this read-only scan? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Cancelled; nothing was read.")
            return 1
    categories = [c.strip() for c in args.categories.split(",") if c.strip()]
    request = ScanRequest(authorized_root=str(root), include_processes=not args.no_processes,
                          category_ids=categories, limits=limits)
    report = pipeline.run(request, preview, planned, use_ai=not args.no_ai,
                          model=args.model, endpoint=args.endpoint)
    store = Store(args.store)
    store.save_report(report)
    print_report(report)
    print(f"\nSaved to {store.path}. Review with: python -m wooa review {report.report_id} <rec-id> accept")
    return 0


def cmd_show(args) -> int:
    store = Store(args.store)
    print_report(store.load_report(args.report))
    return 0


def cmd_review(args) -> int:
    store = Store(args.store)
    report = store.load_report(args.report)
    current = {r.id: r for r in report.recommendations}
    if args.rec not in current:
        raise NotFound(f"No recommendation '{args.rec}'")
    expected = args.revision if args.revision is not None else current[args.rec].revision
    decision = {"accept": "accepted", "reject": "rejected", "defer": "deferred", "correct": "corrected"}[args.decision]
    correction = None
    if decision == "corrected":
        if not args.category:
            print("'correct' needs --category NAME", file=sys.stderr)
            return 2
        correction = {"category": args.category}
    rec = store.review(report.report_id, args.rec, decision, expected, correction)
    print(f"Recorded: {args.rec} -> {rec.review_status} (revision {rec.revision}). No action was performed.")
    return 0


def cmd_history(args) -> int:
    store = Store(args.store)
    revs, events = store.history(args.report, args.rec)
    for r in revs:
        print(f"rev {r.revision}: {r.title} (category={r.proposed_category})")
    for e in events:
        extra = f" {e.correction}" if e.correction else ""
        print(f"  {e.timestamp:%Y-%m-%d %H:%M:%S} on rev {e.expected_revision}: {e.decision}{extra}")
    return 0


def cmd_export(args) -> int:
    store = Store(args.store)
    report = store.load_report(args.report)
    dest = Path(args.dest).resolve()
    root = Path(report.request.authorized_root)
    if dest == root or root in dest.parents:
        print("Refusing to write the export inside the analyzed folder (inputs stay untouched).", file=sys.stderr)
        return 2
    path = store.export(report.report_id, dest, redact_paths=args.redact_paths)
    print(f"Exported to {path}")
    return 0


def cmd_check_ai(args) -> int:
    client = ai.OllamaClient(args.endpoint, args.model)
    gate = client.gate(ScanLimits())
    print(("AI available: " if gate.ok else "AI unavailable: ") + gate.reason)
    if gate.model_digest:
        print(f"Model digest: {gate.model_digest}")
    return 0 if gate.ok else 1


def cmd_serve(args) -> int:
    from .webapp import serve

    serve(port=args.port, store_path=args.store, model=args.model, endpoint=args.endpoint,
          open_browser=not args.no_browser)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="wooa", description="Windows Optimization and Organization Assistant "
                                "(read-only; produces recommendations, never actions)")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--store", type=Path, default=None, help="SQLite store path (default: %%LOCALAPPDATA%%\\WOOA\\wooa.db)")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("scan", help="preview scope, then analyze one folder (+ process snapshot)")
    s.add_argument("folder")
    s.add_argument("--categories", default=",".join(DEFAULT_CATEGORIES),
                   help="comma-separated category ids for the model to choose from")
    s.add_argument("--no-processes", action="store_true", help="skip the process snapshot")
    s.add_argument("--no-ai", action="store_true", help="deterministic partial report only")
    s.add_argument("--model", default=ai.DEFAULT_MODEL)
    s.add_argument("--endpoint", default=ai.DEFAULT_ENDPOINT)
    s.add_argument("--allow-cloud-synced", action="store_true")
    s.add_argument("--yes", "-y", action="store_true", help="skip the confirmation prompt")
    s.set_defaults(func=cmd_scan)

    s = sub.add_parser("show", help="show a saved report ('latest' works)")
    s.add_argument("report")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("review", help="record accept/reject/defer/correct (never executes anything)")
    s.add_argument("report")
    s.add_argument("rec")
    s.add_argument("decision", choices=["accept", "reject", "defer", "correct"])
    s.add_argument("--revision", type=int, help="expected revision (detects stale reviews)")
    s.add_argument("--category", help="new category for 'correct'")
    s.set_defaults(func=cmd_review)

    s = sub.add_parser("history", help="show every revision and decision for one recommendation")
    s.add_argument("report")
    s.add_argument("rec")
    s.set_defaults(func=cmd_history)

    s = sub.add_parser("export", help="write the full report as JSON, including the document text WOOA read")
    s.add_argument("report")
    s.add_argument("dest")
    s.add_argument("--redact-paths", action="store_true")
    s.set_defaults(func=cmd_export)

    s = sub.add_parser("check-ai", help="check the local model runtime and resource gate")
    s.add_argument("--model", default=ai.DEFAULT_MODEL)
    s.add_argument("--endpoint", default=ai.DEFAULT_ENDPOINT)
    s.set_defaults(func=cmd_check_ai)

    s = sub.add_parser("serve", help="open the web interface (this computer only)")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--model", default=ai.DEFAULT_MODEL)
    s.add_argument("--endpoint", default=ai.DEFAULT_ENDPOINT)
    s.add_argument("--no-browser", action="store_true", help="don't open a browser window")
    s.set_defaults(func=cmd_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (NotFound, RevisionConflict) as e:
        print(str(e), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
