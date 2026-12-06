"""C8 store, review and export - FR-06, FR-08, NFR-02, NFR-12.

Every expected result was decided by the author (AGENTS.md rule 6) on 2026-12-06.
"""

import sqlite3

from tests.helpers import make_files, tree_fingerprint
from wooa.models import AnalysisReport, Recommendation, ScanRequest, ScopePreview, TextEvidence
from wooa.store import RevisionConflict

DOCUMENT_SENTENCE = "a sentence that only appears inside the document"


def tiny_report(root="C:/demo") -> AnalysisReport:
    rec = Recommendation(id="cat-f0001", kind="category_placement", title="t", source_refs=["f0001"],
                         rationale="r", likely_consequence="c", uncertainty="low",
                         proposed_category="coursework", method="m", versions={})
    ev = TextEvidence(file_id="f0001", content_hash="x", extractor_version="test", refs=["page 1"],
                      text="[page 1]\n" + DOCUMENT_SENTENCE, char_count=len(DOCUMENT_SENTENCE))
    return AnalysisReport(
        request=ScanRequest(authorized_root=root, category_ids=["coursework", "finance"]),
        scope=ScopePreview(authorized_root=root, include_processes=False, files=[], total_bytes=0,
                           exclusions=[]),
        evidence=[ev],
        recommendations=[rec])


def test_1_accept_then_status(store):
    r = tiny_report()
    store.save_report(r)
    store.review(r.report_id, "cat-f0001", "accepted", expected_revision=1)
    status = store.load_report(r.report_id).recommendations[0].review_status
    assert status == "accepted"


def test_2_correction_creates_accepted_revision(store):
    r = tiny_report()
    store.save_report(r)
    store.review(r.report_id, "cat-f0001", "corrected", 1, {"category": "finance"})
    current = store.load_report(r.report_id).recommendations[0]
    revs, events = store.history(r.report_id, "cat-f0001")
    # Author: version 2, counts as accepted (you chose it yourself), and both
    # versions stay in history (NFR-12) - the page only shows the newest.
    assert current.revision == 2
    assert current.review_status == "accepted"
    assert current.proposed_category == "finance"
    assert len(revs) == 2


def test_3_stale_tab_is_refused(store):
    r = tiny_report()
    store.save_report(r)
    store.review(r.report_id, "cat-f0001", "corrected", 1, {"category": "finance"})
    raised = False
    try:
        store.review(r.report_id, "cat-f0001", "accepted", expected_revision=1)
    except RevisionConflict:
        raised = True
    # Author: refuse the click from the out-of-date tab (the page then refreshes itself).
    assert raised is True


def test_4_history_cannot_be_deleted(store):
    r = tiny_report()
    store.save_report(r)
    store.review(r.report_id, "cat-f0001", "deferred", 1)
    blocked = False
    try:
        with store.db:
            store.db.execute("DELETE FROM review_events")
    except sqlite3.IntegrityError:
        blocked = True
    # Author: nothing may be deleted without the user's permission.
    assert blocked is True


def test_5_export_includes_document_text(store, tmp_path):
    r = tiny_report()
    store.save_report(r)
    out = store.export(r.report_id, tmp_path / "report.json")
    text = out.read_text(encoding="utf-8")
    # Author (design change to FR-08): the export is the finished record of the
    # scan, including the text WOOA read from each document.
    assert DOCUMENT_SENTENCE in text


def test_6_full_scan_leaves_inputs_unchanged(tmp_path, store):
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
    # Author: with no actions chosen by the user, every file is exactly unchanged.
    assert before == after
