"""C4 duplicate verification - FR-04, NFR-05. Rule 3: hand-defined cases.

Each test builds inputs and runs C4. Fill in `expected` by hand from the
requirement, delete the skip marker, and run pytest.
"""

import os

import pytest

from tests.helpers import TODO, make_files, preview_and_inventory, run_c4


@pytest.mark.skip(reason=TODO)
def test_renamed_identical_copy(tmp_path):
    """FR-04: two files, different names, identical bytes."""
    make_files(tmp_path, {"report.txt": b"same bytes", "sub/report (1).txt": b"same bytes"})
    groups, errors, _ = run_c4(tmp_path)
    expected = None  # TODO: list of groups, each a sorted list of paths
    assert groups == expected


@pytest.mark.skip(reason=TODO)
def test_same_name_different_content(tmp_path):
    """FR-04: same filename in two folders, different bytes."""
    make_files(tmp_path, {"a/notes.txt": b"version A", "b/notes.txt": b"version B"})
    groups, errors, _ = run_c4(tmp_path)
    expected = None  # TODO
    assert groups == expected


@pytest.mark.skip(reason=TODO)
def test_same_size_different_content(tmp_path):
    """NFR-05: equal size forces hashing; contents differ in one byte."""
    make_files(tmp_path, {"x.bin": b"AAAA", "y.bin": b"AAAB"})
    groups, errors, _ = run_c4(tmp_path)
    expected = None  # TODO
    assert groups == expected


@pytest.mark.skip(reason=TODO)
def test_zero_byte_files(tmp_path):
    """Design 7.4 rule 3: zero-byte files with different extensions."""
    make_files(tmp_path, {"empty1.txt": b"", "empty2.dat": b""})
    groups, errors, _ = run_c4(tmp_path)
    expected = None  # TODO
    assert groups == expected


@pytest.mark.skip(reason=TODO)
def test_three_copies_and_one_different(tmp_path):
    """Three identical files plus one same-size file with other bytes."""
    make_files(tmp_path, {"c1.txt": b"12345", "c2.txt": b"12345", "c3.txt": b"12345", "d.txt": b"54321"})
    groups, errors, records = run_c4(tmp_path)
    expected_groups = None  # TODO
    assert groups == expected_groups
    # Optional: also check DuplicateGroup.redundant_bytes against a hand-computed value.


@pytest.mark.skip(reason=TODO)
def test_file_changed_after_preview(tmp_path):
    """NFR-05: a file modified between the scope preview and verification."""
    make_files(tmp_path, {"a.txt": b"same", "b.txt": b"same"})
    _, records = preview_and_inventory(tmp_path)
    # Change b.txt after the preview recorded its size/mtime.
    (tmp_path / "b.txt").write_bytes(b"same")
    os.utime(tmp_path / "b.txt", ns=(1_000_000_000, 1_000_000_000))
    groups, errors, records = run_c4(tmp_path, records)
    expected_groups = None  # TODO
    expected_error_codes = None  # TODO: e.g. a list of ErrorCode values
    assert groups == expected_groups
    assert [e.code for e in errors] == expected_error_codes


@pytest.mark.skip(reason=TODO)
def test_file_deleted_after_preview(tmp_path):
    """A file that disappears between preview and verification."""
    make_files(tmp_path, {"a.txt": b"same", "b.txt": b"same"})
    _, records = preview_and_inventory(tmp_path)
    (tmp_path / "b.txt").unlink()
    groups, errors, records = run_c4(tmp_path, records)
    expected_groups = None  # TODO
    expected_error_codes = None  # TODO
    assert groups == expected_groups
    assert [e.code for e in errors] == expected_error_codes
