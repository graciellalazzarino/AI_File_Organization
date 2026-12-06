"""C2 scope gate - FR-01, design 7.4 rule 1."""

import os
import subprocess

import pytest

from tests.helpers import TODO, make_files
from wooa.models import ScanLimits
from wooa.scope import ScopeRejected, build_preview, validate_root


@pytest.mark.skip(reason=TODO)
@pytest.mark.parametrize("root", [
    r"C:\Windows",
    r"C:\Program Files",
    r"\\server\share",
    "C:\\",
    os.environ.get("LOCALAPPDATA", r"C:\Users\Default\AppData\Local"),
])
def test_disallowed_roots(root):
    rejected = False
    try:
        validate_root(root)
    except ScopeRejected:
        rejected = True
    expected = None  # TODO: True or False
    assert rejected == expected


@pytest.mark.skip(reason=TODO)
def test_preview_lists_files(tmp_path):
    make_files(tmp_path, {"a.txt": b"1", "sub/b.txt": b"22"})
    preview, planned = build_preview(tmp_path, ScanLimits(), include_processes=False)
    expected_files = None  # TODO: sorted list of relative paths
    expected_total_bytes = None  # TODO
    assert sorted(preview.files) == expected_files
    assert preview.total_bytes == expected_total_bytes


@pytest.mark.skip(reason=TODO)
def test_file_count_limit(tmp_path):
    """Design 7.5: larger selections produce an explicit limit notice."""
    make_files(tmp_path, {f"f{i}.txt": b"x" for i in range(5)})
    preview, planned = build_preview(tmp_path, ScanLimits(max_files=3), include_processes=False)
    expected_file_count = None  # TODO
    expected_has_notice = None  # TODO: True or False
    assert len(preview.files) == expected_file_count
    assert (preview.limit_notice is not None) == expected_has_notice


@pytest.mark.skip(reason=TODO)
def test_junction_inside_root(tmp_path):
    """A directory junction pointing outside the root (Windows mklink /J; no admin needed)."""
    outside = tmp_path / "outside"
    root = tmp_path / "root"
    make_files(outside, {"secret.txt": b"outside the root"})
    root.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "link"), str(outside)],
                   check=True, capture_output=True)
    preview, planned = build_preview(root, ScanLimits(), include_processes=False)
    expected_files = None  # TODO
    expected_excluded = None  # TODO: list of excluded relative paths
    assert sorted(preview.files) == expected_files
    assert sorted(e.rel_path for e in preview.exclusions) == expected_excluded
