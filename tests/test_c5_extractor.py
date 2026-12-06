"""C5 document extractor - design 7.4 rule 4, NFR-10."""

import zipfile

import docx
import pytest
from pypdf import PdfWriter

from tests.helpers import TODO, make_files, preview_and_inventory
from wooa.extractor import extract
from wooa.models import ScanLimits


def extract_one(root, name, limits=None):
    _, records = preview_and_inventory(root)
    rec = next(r for r in records if r.rel_path == name)
    return extract(root, rec, limits or ScanLimits())


@pytest.mark.skip(reason=TODO)
def test_plain_txt(tmp_path):
    make_files(tmp_path, {"a.txt": "Héllo, wörld\n".encode("utf-8")})
    ev = extract_one(tmp_path, "a.txt")
    expected_status = None  # TODO
    assert ev.read_status == expected_status


@pytest.mark.skip(reason=TODO)
def test_docx(tmp_path):
    d = docx.Document()
    d.add_paragraph("Monthly budget")
    d.save(tmp_path / "b.docx")
    ev = extract_one(tmp_path, "b.docx")
    expected_status = None  # TODO
    expected_refs = None  # TODO
    assert ev.read_status == expected_status
    assert ev.refs == expected_refs


@pytest.mark.skip(reason=TODO)
def test_image_only_pdf(tmp_path):
    w = PdfWriter()
    w.add_blank_page(200, 200)
    with open(tmp_path / "scan.pdf", "wb") as f:
        w.write(f)
    ev = extract_one(tmp_path, "scan.pdf")
    expected_error_code = None  # TODO
    assert (ev.error.code if ev.error else None) == expected_error_code


@pytest.mark.skip(reason=TODO)
def test_encrypted_pdf(tmp_path):
    w = PdfWriter()
    w.add_blank_page(200, 200)
    w.encrypt("pw")
    with open(tmp_path / "locked.pdf", "wb") as f:
        w.write(f)
    ev = extract_one(tmp_path, "locked.pdf")
    expected_error_code = None  # TODO
    assert (ev.error.code if ev.error else None) == expected_error_code


@pytest.mark.skip(reason=TODO)
def test_malformed_docx(tmp_path):
    make_files(tmp_path, {"broken.docx": b"this is not a zip file"})
    ev = extract_one(tmp_path, "broken.docx")
    expected_error_code = None  # TODO
    assert (ev.error.code if ev.error else None) == expected_error_code


@pytest.mark.skip(reason=TODO)
def test_legacy_doc(tmp_path):
    make_files(tmp_path, {"old.doc": b"\xd0\xcf\x11\xe0 legacy"})
    ev = extract_one(tmp_path, "old.doc")
    expected_error_code = None  # TODO
    assert (ev.error.code if ev.error else None) == expected_error_code


@pytest.mark.skip(reason=TODO)
def test_decompression_bomb_docx(tmp_path):
    """A small zip that expands past max_docx_uncompressed_bytes."""
    with zipfile.ZipFile(tmp_path / "bomb.docx", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"0" * (60 * 1024 * 1024))
    ev = extract_one(tmp_path, "bomb.docx")
    expected_error_code = None  # TODO
    assert (ev.error.code if ev.error else None) == expected_error_code


@pytest.mark.skip(reason=TODO)
def test_truncation(tmp_path):
    make_files(tmp_path, {"long.txt": b"a" * 5000})
    ev = extract_one(tmp_path, "long.txt", ScanLimits(max_extract_chars=1000))
    expected_truncated = None  # TODO: True or False
    assert ev.truncated == expected_truncated
