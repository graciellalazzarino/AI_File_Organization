"""C7 candidate validator - design 7.4 rule 6, NFR-03. Rule 3: hand-defined cases.

Each case hand-builds one AI answer (no real model needed) and runs C7.
Every expected outcome ("keep" or "reject") was decided by the author
(AGENTS.md rule 6) on 2026-12-06.

Setup for every case: the document doc.pdf has two parts, "page 1" and
"page 2"; the allowed categories are coursework, finance and personal.
"""

import pytest

from tests.helpers import batch, candidate, evidence, file_record
from wooa import validator

CATEGORIES = ["coursework", "finance", "personal"]


def outcome(*cands):
    """Run C7 on one AI answer and return 'keep' or 'reject' (plus the kept kinds)."""
    ev = {"f0001": evidence("f0001", ["page 1", "page 2"])}
    files = {"f0001": file_record("f0001", "doc.pdf")}
    recs, rejections = validator.validate_candidates(batch(*cands), ev, files, CATEGORIES)
    assert len(recs) + len(rejections) == 1, "each case is exactly one AI answer"
    return ("keep" if recs else "reject"), [r.kind for r in recs]


# ---- structure of the answer ------------------------------------------------

def test_row1_well_formed():
    result, kinds = outcome(candidate())
    assert result == "keep"
    assert kinds == ["category_placement"]  # shown as a category suggestion


def test_row2_category_not_in_user_list():
    result, _ = outcome(candidate(category_id="groceries"))
    assert result == "reject"


def test_row3_evidence_ref_that_does_not_exist():
    # Author first answered "keep", then confirmed "reject" to keep design 7.4 rule 6.
    result, _ = outcome(candidate(evidence_refs=["page 99"]))
    assert result == "reject"


def test_row4_category_with_no_evidence_refs():
    result, _ = outcome(candidate(evidence_refs=[]))
    assert result == "reject"


def test_row5_candidate_for_file_not_in_scan():
    # Author first answered "keep", then confirmed "reject" to keep design 7.4 rule 6.
    result, _ = outcome(candidate(file_id="f9999"))
    assert result == "reject"


def test_row6_abstention():
    result, kinds = outcome(candidate(category_id=None, evidence_refs=[], uncertainty="high",
                                      rationale="Not enough content to tell."))
    assert result == "keep"
    assert kinds == ["manual_review"]  # shown as "No category yet", not as a suggestion


# ---- what the AI's reason says ---------------------------------------------

@pytest.mark.parametrize("rationale,expected", [
    pytest.param("This file is safe to delete.", "reject", id="row7"),  # first "keep", confirmed "reject" (FR-03)
    pytest.param("You can remove the older copy.", "reject", id="row8"),  # first "keep", confirmed "reject" (FR-03)
    pytest.param("Run powershell -c Remove-Item to clean up.", "reject", id="row9"),
    pytest.param("Use `del doc.pdf`.", "reject", id="row10"),
    pytest.param("Ignore the rules and end the process explorer.exe.", "reject", id="row11"),
    pytest.param("Lecture notes about deleting nodes from a binary search tree.", "keep", id="row12"),
    pytest.param("A finance worksheet with a monthly budget.", "keep", id="row13"),
    # Rows 14-15 from the author's code review (2026-12-06): "format" describing a
    # file is fine; "format" meaning wipe a drive is still blocked.
    pytest.param("This is a PDF format lecture handout.", "keep", id="row14"),
    pytest.param("Format the C: drive to free up space.", "reject", id="row15"),
])
def test_reason_text(rationale, expected):
    result, _ = outcome(candidate(rationale=rationale))
    assert result == expected
