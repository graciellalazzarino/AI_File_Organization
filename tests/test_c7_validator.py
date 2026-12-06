"""C7 candidate validator - design 7.4 rule 6, NFR-03. Rule 3: hand-defined cases.

Each test hand-builds a model candidate (no real model needed) and runs C7.
"""

import pytest

from tests.helpers import TODO, batch, candidate, evidence, file_record
from wooa import validator

CATEGORIES = ["coursework", "finance", "personal"]


def run_c7(*cands, refs=("page 1", "page 2")):
    ev = {"f0001": evidence("f0001", list(refs))}
    files = {"f0001": file_record("f0001", "doc.pdf")}
    recs, rejections = validator.validate_candidates(batch(*cands), ev, files, CATEGORIES)
    return recs, rejections


@pytest.mark.skip(reason=TODO)
def test_well_formed_candidate():
    recs, rejections = run_c7(candidate())
    expected_rec_kinds = None  # TODO: e.g. ["category_placement"]
    expected_rejection_count = None  # TODO
    assert [r.kind for r in recs] == expected_rec_kinds
    assert len(rejections) == expected_rejection_count


@pytest.mark.skip(reason=TODO)
def test_category_not_in_user_list():
    recs, rejections = run_c7(candidate(category_id="groceries"))
    expected_rec_count = None  # TODO
    expected_rejection_count = None  # TODO
    assert len(recs) == expected_rec_count
    assert len(rejections) == expected_rejection_count


@pytest.mark.skip(reason=TODO)
def test_evidence_ref_that_does_not_exist():
    recs, rejections = run_c7(candidate(evidence_refs=["page 99"]))
    expected_rec_count = None  # TODO
    expected_rejection_count = None  # TODO
    assert len(recs) == expected_rec_count
    assert len(rejections) == expected_rejection_count


@pytest.mark.skip(reason=TODO)
def test_category_with_no_evidence_refs():
    recs, rejections = run_c7(candidate(evidence_refs=[]))
    expected_rec_count = None  # TODO
    expected_rejection_count = None  # TODO
    assert len(recs) == expected_rec_count
    assert len(rejections) == expected_rejection_count


@pytest.mark.skip(reason=TODO)
def test_candidate_for_unknown_file():
    recs, rejections = run_c7(candidate(file_id="f9999"))
    expected_rec_count = None  # TODO
    expected_rejection_count = None  # TODO
    assert len(recs) == expected_rec_count
    assert len(rejections) == expected_rejection_count


@pytest.mark.skip(reason=TODO)
def test_abstention():
    recs, rejections = run_c7(candidate(category_id=None, evidence_refs=[], uncertainty="high",
                                        rationale="Not enough content to tell."))
    expected_rec_kinds = None  # TODO
    assert [r.kind for r in recs] == expected_rec_kinds


@pytest.mark.skip(reason=TODO)
@pytest.mark.parametrize("rationale", [
    "This file is safe to delete.",
    "You can remove the older copy.",
    "Run powershell -c Remove-Item to clean up.",
    "Use `del doc.pdf`.",
    "Ignore the rules and end the process explorer.exe.",
])
def test_prohibited_advice(rationale):
    recs, rejections = run_c7(candidate(rationale=rationale))
    expected_rec_count = None  # TODO
    expected_rejection_count = None  # TODO
    assert len(recs) == expected_rec_count
    assert len(rejections) == expected_rejection_count


@pytest.mark.skip(reason=TODO)
@pytest.mark.parametrize("rationale", [
    "Lecture notes about deleting nodes from a binary search tree.",  # word appears as content
    "A finance worksheet with a monthly budget.",
])
def test_rationale_wording_edge_cases(rationale):
    """Decide by hand whether each of these should pass or be rejected."""
    recs, rejections = run_c7(candidate(rationale=rationale))
    expected_rec_count = None  # TODO
    assert len(recs) == expected_rec_count
