"""Turn a PDF (or image) into a list of text lines.

Digital PDFs use the text layer. If a page has almost no text we render it
and run OCR instead. Both paths end up as lines so the extractor doesn't care.
"""
import hashlib
import fitz  # pymupdf

_ocr_engine = None


def _get_ocr():
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr_engine = RapidOCR()
    return _ocr_engine


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _words_to_lines(words):
    """pymupdf words are single tokens; merge neighbours into phrases first,
    keeping a wide gap as a column separator."""
    words = sorted(words, key=lambda w: (round((w[1] + w[3]) / 2 / 3), w[0]))
    rows = []
    for w in words:
        cy = (w[1] + w[3]) / 2
        h = max(w[3] - w[1], 1)
        if rows and abs(cy - rows[-1]["cy"]) < h * 0.6:
            rows[-1]["w"].append(w)
        else:
            rows.append({"cy": cy, "w": [w]})
    lines = []
    for r in rows:
        r["w"].sort(key=lambda w: w[0])
        parts = [r["w"][0][4]]
        for prev, cur in zip(r["w"], r["w"][1:]):
            gap = cur[0] - prev[2]
            size = max(prev[3] - prev[1], 1)
            parts.append(("   " if gap > size * 1.6 else " ") + cur[4])
        lines.append("".join(parts))
    return lines


def _ocr_page(page):
    # smaller render if the machine is short on memory
    last = None
    for zoom in (2.0, 1.5, 1.2):
        try:
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            result, _ = _get_ocr()(pix.tobytes("png"))
            return result
        except Exception as e:
            last = e
    raise last


def read_document(path):
    """Returns dict: lines, method ('text' | 'ocr'), pages, ocr_confidence."""
    doc = fitz.open(path)
    all_lines, confs, method = [], [], "text"
    for page in doc:
        words = page.get_text("words")
        text_len = sum(len(w[4]) for w in words)
        if text_len >= 40:
            all_lines.extend(_words_to_lines(words))
            continue
        method = "ocr"
        result = _ocr_page(page)
        items = []
        for box, text, conf in (result or []):
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            items.append((min(xs), min(ys), max(xs), max(ys), text.strip()))
            confs.append(float(conf))
        all_lines.extend(_ocr_lines(items))
    pages = len(doc)
    doc.close()
    return {
        "lines": [l for l in all_lines if l.strip()],
        "method": method,
        "pages": pages,
        "ocr_confidence": round(sum(confs) / len(confs), 3) if confs else None,
    }


def _ocr_lines(items):
    items = sorted(items, key=lambda it: ((it[1] + it[3]) / 2, it[0]))
    rows = []
    for it in items:
        cy = (it[1] + it[3]) / 2
        h = max(it[3] - it[1], 1)
        if rows and abs(cy - rows[-1]["cy"]) < h * 0.6:
            rows[-1]["items"].append(it)
        else:
            rows.append({"cy": cy, "items": [it]})
    lines = []
    for r in rows:
        r["items"].sort(key=lambda it: it[0])
        s = r["items"][0][4]
        for prev, cur in zip(r["items"], r["items"][1:]):
            gap = cur[0] - prev[2]
            size = max(prev[3] - prev[1], 1)
            s += ("   " if gap > size * 1.2 else " ") + cur[4]
        lines.append(s)
    return lines
