"""C5 document extractor - design 7.4 rule 4, NFR-10.

Every expected result was decided by the author (AGENTS.md rule 6) on 2026-12-06.
"""

import zipfile

import docx
from pypdf import PdfWriter

from tests.helpers import make_files, preview_and_inventory
from wooa.extractor import extract
from wooa.models import ScanLimits


def extract_one(root, name, limits=None):
    _, records = preview_and_inventory(root)
    rec = next(r for r in records if r.rel_path == name)
    return extract(root, rec, limits or ScanLimits())


def code(ev):
    return ev.error.code if ev.error else None


def test_1_plain_txt(tmp_path):
    make_files(tmp_path, {"a.txt": "Héllo, wörld\n".encode("utf-8")})
    ev = extract_one(tmp_path, "a.txt")
    # Author: just read the text, no message.
    assert ev.read_status == "ok"
    assert code(ev) is None


def test_2_docx(tmp_path):
    d = docx.Document()
    d.add_paragraph("Monthly budget")
    d.save(tmp_path / "b.docx")
    ev = extract_one(tmp_path, "b.docx")
    # Author: the text is read and its one paragraph is labelled "paragraph 1".
    assert ev.read_status == "ok"
    assert ev.refs == ["paragraph 1"]


def test_3_image_only_pdf(tmp_path):
    w = PdfWriter()
    w.add_blank_page(200, 200)
    with open(tmp_path / "scan.pdf", "wb") as f:
        w.write(f)
    ev = extract_one(tmp_path, "scan.pdf")
    assert code(ev) == "UNSUPPORTED_FORMAT"


def test_4_password_protected_pdf(tmp_path):
    w = PdfWriter()
    w.add_blank_page(200, 200)
    w.encrypt("pw")
    with open(tmp_path / "locked.pdf", "wb") as f:
        w.write(f)
    ev = extract_one(tmp_path, "locked.pdf")
    # Author: a password is an access restriction (changed from UNSUPPORTED_FORMAT).
    assert code(ev) == "ACCESS_DENIED"


def test_5_broken_docx(tmp_path):
    make_files(tmp_path, {"broken.docx": b"this is not a zip file"})
    ev = extract_one(tmp_path, "broken.docx")
    # Author: a new FILE_DAMAGED code, so users are told the file itself is broken.
    assert code(ev) == "FILE_DAMAGED"


def test_6_legacy_doc(tmp_path):
    make_files(tmp_path, {"old.doc": b"\xd0\xcf\x11\xe0 legacy"})
    ev = extract_one(tmp_path, "old.doc")
    assert code(ev) == "UNSUPPORTED_FORMAT"


def test_7_decompression_bomb_docx(tmp_path):
    """A small zip that expands past max_docx_uncompressed_bytes (50 MB)."""
    with zipfile.ZipFile(tmp_path / "bomb.docx", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"0" * (60 * 1024 * 1024))
    ev = extract_one(tmp_path, "bomb.docx")
    assert code(ev) == "LIMIT_EXCEEDED"


def test_8_long_text_is_cut_short(tmp_path):
    make_files(tmp_path, {"long.txt": b"a" * 5000})
    ev = extract_one(tmp_path, "long.txt", ScanLimits(max_extract_chars=1000))
    # Author: read the first part and visibly mark it "cut short" (design 7.4 rule 4).
    assert ev.read_status == "ok"
    assert ev.truncated is True
