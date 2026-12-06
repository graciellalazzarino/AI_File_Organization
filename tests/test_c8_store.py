"""C8 store, review and export - FR-06, FR-08, NFR-02, NFR-12."""

import sqlite3

import pytest

from tests.helpers import TODO, make_files, tree_fingerprint
from wooa.models import AnalysisReport, Recommendation, ScanRequest, ScopePreview
from wooa.store import RevisionConflict


def tiny_report(root="C:/demo") -> AnalysisReport:
    rec = Recommendation(id="cat-f0001", kind="category_placement", title="t", source_refs=["f0001"],
                         rationale="r", likely_consequence="c", uncertainty="low",
                         proposed_category="coursework", method="m", versions={})
    return AnalysisReport(
        request=ScanRequest(authorized_root=root, category_ids=["coursework", "finance"]),
        scope=ScopePreview(authorized_root=root, include_processes=False, files=[], total_bytes=0,
                           exclusions=[]),
        recommendations=[rec])


@pytest.mark.skip(reason=TODO)
def test_accept_then_status(store):
    r = tiny_report()
    store.save_report(r)
    store.review(r.report_id, "cat-f0001", "accepted", expected_revision=1)
    status = store.load_report(r.report_id).recommendations[0].review_status
    expected = None  # TODO
    assert status == expected


@pytest.mark.skip(reason=TODO)
def test_correction_creates_revision(store):
    r = tiny_report()
    store.save_report(r)
    store.review(r.report_id, "cat-f0001", "corrected", 1, {"category": "finance"})
    current = store.load_report(r.report_id).recommendations[0]
    revs, events = store.history(r.report_id, "cat-f0001")
    expected_revision = None  # TODO
    expected_status = None  # TODO
    expected_history_length = None  # TODO: number of stored revisions
    assert current.revision == expected_revision
    assert current.review_status == expected_status
    assert len(revs) == expected_history_length


@pytest.mark.skip(reason=TODO)
def test_stale_revision(store):
    r = tiny_report()
    store.save_report(r)
    store.review(r.report_id, "cat-f0001", "corrected", 1, {"category": "finance"})
    raised = False
    try:
        store.review(r.report_id, "cat-f0001", "accepted", expected_revision=1)
    except RevisionConflict:
        raised = True
    expected = None  # TODO: True or False
    assert raised == expected


@pytest.mark.skip(reason=TODO)
def test_history_cannot_be_deleted(store):
    r = tiny_report()
    store.save_report(r)
    store.review(r.report_id, "cat-f0001", "deferred", 1)
    blocked = False
    try:
        with store.db:
            store.db.execute("DELETE FROM review_events")
    except sqlite3.IntegrityError:
        blocked = True
    expected = None  # TODO: True or False
    assert blocked == expected


@pytest.mark.skip(reason=TODO)
def test_export_excludes_document_text(store, tmp_path):
    r = tiny_report()
    store.save_report(r)
    out = store.export(r.report_id, tmp_path / "report.json")
    text = out.read_text(encoding="utf-8")
    secret = "a sentence that would only appear inside a document"
    expected = None  # TODO: True or False
    assert (secret in text) == expected


@pytest.mark.skip(reason=TODO)
def test_full_scan_leaves_inputs_unchanged(tmp_path, store):
    """NFR-02: before/after fingerprints of every input file."""
    from wooa import pipeline
    from wooa.models import ScanLimits
    from wooa.scope import build_preview

    root = make_files(tmp_path / "in", {"a.txt": b"hello", "b.txt": b"hello", "c.txt": b"other"})
    before = tree_fingerprint(root)
    preview, planned = build_preview(root, ScanLimits(), include_processes=False)
    req = ScanRequest(authorized_root=str(root), include_processes=False, category_ids=["x"])
    report = pipeline.run(req, preview, planned, use_ai=False, log=lambda *_: None)
    store.save_report(report)
    after = tree_fingerprint(root)
    expected = None  # TODO: True or False for "before == after"
    assert (before == after) == expected
