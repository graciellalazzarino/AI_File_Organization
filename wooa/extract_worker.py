"""C5 worker process: extract text from ONE file and print JSON to stdout.

Run only by ``extractor.py`` as a separate process so a parser crash or hang
can be killed without affecting the main pipeline. It never executes macros
or embedded objects, never writes files, and parses DOCX zip members in memory.

NOTE (design 7.4 "Parser isolation gate"): a subprocess is NOT a security
sandbox. CPU/memory/network limits are not yet OS-enforced on Windows, so
until they are, only run this on synthetic or trusted course fixtures.
"""

from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from io import BytesIO


def _out(**kw) -> None:
    sys.stdout.write(json.dumps(kw))


def _limit(code: str, message: str) -> None:
    _out(ok=False, code=code, message=message)


def extract_txt(data: bytes):
    from charset_normalizer import from_bytes

    if not data:
        return [("lines 1-0", "")]
    best = from_bytes(data).best()
    if best is None:
        return None
    text = str(best)
    lines = text.splitlines()
    return [(f"lines {i + 1}-{min(i + 50, len(lines))}", "\n".join(lines[i:i + 50]))
            for i in range(0, max(len(lines), 1), 50)]


def extract_pdf(data: bytes):
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        return "encrypted"
    return [(f"page {i}", page.extract_text() or "") for i, page in enumerate(reader.pages, start=1)]


def extract_docx(data: bytes, max_uncompressed: int):
    with zipfile.ZipFile(BytesIO(data)) as z:
        total = sum(info.file_size for info in z.infolist())
        if total > max_uncompressed:
            return "too_big"
    import docx  # python-docx

    document = docx.Document(BytesIO(data))
    parts = [(f"paragraph {i}", p.text) for i, p in enumerate(document.paragraphs, start=1) if p.text.strip()]
    for t, table in enumerate(document.tables, start=1):
        for r, row in enumerate(table.rows, start=1):
            cells = " | ".join(c.text.strip() for c in row.cells)
            if cells.strip(" |"):
                parts.append((f"table {t} row {r}", cells))
    return parts


def main(argv: list[str]) -> None:
    path, ext, max_bytes, max_chars, max_unz = argv[1], argv[2].lower(), int(argv[3]), int(argv[4]), int(argv[5])
    with open(path, "rb") as f:  # read-only
        data = f.read(max_bytes + 1)
    if len(data) > max_bytes:
        return _limit("LIMIT_EXCEEDED", f"file larger than {max_bytes // (1024 * 1024)} MB extraction cap")
    digest = hashlib.blake2b(data, digest_size=32).hexdigest()

    if ext == ".doc":
        return _limit("UNSUPPORTED_FORMAT", "legacy Word .doc is not supported (save as .docx)")
    try:
        if ext == ".txt":
            parts = extract_txt(data)
            if parts is None:
                return _limit("UNSUPPORTED_FORMAT", "text encoding could not be detected")
        elif ext == ".pdf":
            parts = extract_pdf(data)
            if parts == "encrypted":
                return _limit("ACCESS_DENIED", "password-protected PDF; WOOA can't open it")
        elif ext == ".docx":
            parts = extract_docx(data, max_unz)
            if parts == "too_big":
                return _limit("LIMIT_EXCEEDED", "DOCX decompresses beyond the safety limit")
        else:
            return _limit("UNSUPPORTED_FORMAT", f"'{ext or 'no extension'}' files are not extracted")
    except zipfile.BadZipFile:
        return _limit("FILE_DAMAGED", "file is broken or damaged (not a valid Word document)")
    except Exception as e:  # malformed input: report, never crash the pipeline
        return _limit("FILE_DAMAGED", f"file is broken or damaged ({type(e).__name__})")

    if ext == ".pdf" and not any(t.strip() for _, t in parts):
        return _limit("UNSUPPORTED_FORMAT", "PDF has no text layer (image-only); OCR is not performed")

    refs, chunks, used, truncated = [], [], 0, False
    for ref, text in parts:
        if used >= max_chars:
            truncated = True
            break
        take = text[: max_chars - used]
        if len(take) < len(text):
            truncated = True
        if not take.strip():
            continue  # skip empty pages/paragraphs so they can't be cited
        refs.append(ref)
        chunks.append(f"[{ref}]\n{take}")
        used += len(take)
    # content_chars counts document text only, not the [ref] headers.
    _out(ok=True, content_hash=digest, refs=refs, text="\n".join(chunks), truncated=truncated,
         content_chars=used)


if __name__ == "__main__":
    main(sys.argv)
