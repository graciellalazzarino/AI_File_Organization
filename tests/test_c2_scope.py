"""C2 scope gate - FR-01, design 7.4 rule 1.

Every expected result was decided by the author (AGENTS.md rule 6) on 2026-12-06.
"""

import os
import subprocess

import pytest

from tests.helpers import make_files
from wooa.models import ScanLimits
from wooa.scope import ScopeRejected, build_preview, validate_root


@pytest.mark.parametrize("root", [
    pytest.param(r"C:\Windows", id="windows"),
    pytest.param(r"C:\Program Files", id="program-files"),
    pytest.param(r"\\server\share", id="network-share"),
    pytest.param("C:\\", id="whole-drive"),
    pytest.param(os.environ.get("LOCALAPPDATA", r"C:\Users\Default\AppData\Local"), id="app-data"),
])
def test_disallowed_roots(root):
    rejected = False
    try:
        validate_root(root)
    except ScopeRejected:
        rejected = True
    # Author: all five must be refused (app data: "keep it as is").
    assert rejected is True


def test_preview_lists_files(tmp_path):
    make_files(tmp_path, {"a.txt": b"1", "sub/b.txt": b"22"})
    preview, planned = build_preview(tmp_path, ScanLimits(), include_processes=False)
    # Author: both files are listed, 1 + 2 = 3 bytes in total.
    assert sorted(preview.files) == ["a.txt", "sub/b.txt"]
    assert preview.total_bytes == 3


def test_file_count_limit(tmp_path):
    """Design 7.5: larger selections produce an explicit limit notice."""
    make_files(tmp_path, {f"f{i}.txt": b"x" for i in range(5)})
    preview, planned = build_preview(tmp_path, ScanLimits(max_files=3), include_processes=False)
    # Author: only 3 files are included, and the user is told why.
    assert len(preview.files) == 3
    assert preview.limit_notice is not None


def test_junction_inside_root(tmp_path):
    """A directory junction pointing outside the root (Windows mklink /J; no admin needed)."""
    outside = tmp_path / "outside"
    root = tmp_path / "root"
    make_files(outside, {"secret.txt": b"outside the root"})
    root.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "link"), str(outside)],
                   check=True, capture_output=True)
    preview, planned = build_preview(root, ScanLimits(), include_processes=False)
    # Author: nothing behind the link is read; "link" itself is shown as skipped.
    assert sorted(preview.files) == []
    assert sorted(e.rel_path for e in preview.exclusions) == ["link"]
