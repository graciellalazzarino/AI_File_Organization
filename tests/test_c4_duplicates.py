"""C4 duplicate verification - FR-04, NFR-05. Rule 3: hand-defined cases.

Each test builds inputs and runs C4. Fill in `expected` by hand from the
requirement, delete the skip marker, and run pytest.
"""

import os

import pytest

from tests.helpers import make_files, preview_and_inventory, run_c4


def test_renamed_identical_copy(tmp_path):
    """FR-04: two files, different names, identical bytes."""
    make_files(tmp_path, {"report.txt": b"same bytes", "sub/report (1).txt": b"same bytes"})
    groups, errors, _ = run_c4(tmp_path)
    # Expected result decided by the author (AGENTS.md rule 6): one group with both files.
    expected = [["report.txt", "sub/report (1).txt"]]
    assert groups == expected


def test_same_name_different_content(tmp_path):
    """FR-04: same filename in two folders, different bytes."""
    make_files(tmp_path, {"a/notes.txt": b"version A", "b/notes.txt": b"version B"})
    groups, errors, _ = run_c4(tmp_path)
    # Author's expectation: no group. Same name with different contents is not a duplicate.
    expected = []
    assert groups == expected


def test_same_size_different_content(tmp_path):
    """NFR-05: equal size forces hashing; contents differ in one byte."""
    make_files(tmp_path, {"x.bin": b"AAAA", "y.bin": b"AAAB"})
    groups, errors, _ = run_c4(tmp_path)
    # Author's expectation: no group. Equal size alone is not evidence; contents must match.
    expected = []
    assert groups == expected


def test_zero_byte_files(tmp_path):
    """Design 7.4 rule 3: zero-byte files with different extensions."""
    make_files(tmp_path, {"empty1.txt": b"", "empty2.dat": b""})
    groups, errors, _ = run_c4(tmp_path)
    # Author's expectation: empty files are not reported as duplicates of each other.
    expected = []
    assert groups == expected


def test_three_copies_and_one_different(tmp_path):
    """Three identical files plus one same-size file with other bytes."""
    make_files(tmp_path, {"c1.txt": b"12345", "c2.txt": b"12345", "c3.txt": b"12345", "d.txt": b"54321"})
    groups, errors, records = run_c4(tmp_path)
    # Author's expectation: the three matching files form one group; d.txt is not a duplicate.
    # Duplicates are only reported - they may be intentional, so nothing else happens to them.
    expected_groups = [["c1.txt", "c2.txt", "c3.txt"]]
    assert groups == expected_groups


def test_file_changed_after_preview(tmp_path):
    """NFR-05 (revised): a file modified between the scope preview and verification."""
    make_files(tmp_path, {"a.txt": b"same", "b.txt": b"same"})
    _, records = preview_and_inventory(tmp_path)
    # Change b.txt after the preview recorded its size/mtime.
    (tmp_path / "b.txt").write_bytes(b"same")
    os.utime(tmp_path / "b.txt", ns=(1_000_000_000, 1_000_000_000))
    groups, errors, records = run_c4(tmp_path, records)
    # Author's expectation (design change 2026-12-06): the pair is still shown as
    # duplicates, with a warning that b.txt changed so the user can re-check it.
    expected_groups = [["a.txt", "b.txt"]]
    expected_error_codes = ["SOURCE_CHANGED"]
    assert groups == expected_groups
    assert [e.code for e in errors] == expected_error_codes


def test_file_deleted_after_preview(tmp_path):
    """A file that disappears between preview and verification."""
    make_files(tmp_path, {"a.txt": b"same", "b.txt": b"same"})
    _, records = preview_and_inventory(tmp_path)
    (tmp_path / "b.txt").unlink()
    groups, errors, records = run_c4(tmp_path, records)
    # Author's expectation: no group once b.txt is gone, and WOOA reports that it can't be found.
    expected_groups = []
    expected_error_codes = ["SOURCE_CHANGED"]
    assert groups == expected_groups
    assert [e.code for e in errors] == expected_error_codes
