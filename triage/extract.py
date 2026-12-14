"""Pull invoice fields out of text lines.

Rules first (cheap, predictable). If required fields are still missing the
caller can ask the local LLM, but anything it returns has to be found in the
document text or it gets thrown away.
"""
import re
from .util import DATE_RE, money_tokens, parse_date, parse_money, norm_po, norm_name

LABELS = {
    "invoice_number": r'(?:tax\s+)?invoice\s*(?:no\.?|number|num\.?|#)|inv\.?\s*(?:no\.?|#)|document\s*no\.?',
    "invoice_date": r'\b(?<!due )(?<!payment )(?:invoice\s+)?date(?:\s+of\s+issue)?|date\s+issued|issued(?:\s+on)?',
    "due_date": r'due\s*date|payment\s*due|due\s*on|pay\s*by',
    "po_number": r'purchase\s*order(?:\s*(?:no\.?|number|#))?|\bp\.?o\.?(?:\s*(?:no\.?|number|#|ref(?:erence)?))?(?=\s*[:#\-]|\s+(?:PO|\d))|your\s*ref(?:erence)?|order\s*(?:no\.?|ref(?:erence)?)',
}

TOTAL_LABELS = [  # first one that exists wins; later = weaker
    r'grand\s*total', r'total\s*(?:amount\s*)?(?:due|payable)', r'amount\s*due', r'balance\s*due',
    r'invoice\s*total', r'total\s*\(?incl', r'^total\b',
]
SUBTOTAL = r'sub\s*-?\s*total|net\s*(?:amount|total)|total\s*(?:before|excl)'
TAX_LINE = re.compile(r'\b(?:sales\s*tax|vat|gst|tax)\b', re.I)
TAX_EXCLUDE = re.compile(r'tax\s*(?:id|invoice|reg|no|number)|ein|gstin', re.I)
CURRENCY_HINTS = [("USD", r'\$|USD'), ("EUR", r'€|EUR'), ("GBP", r'£|GBP')]
SKIP_VENDOR_LINES = re.compile(r'^(tax\s+)?invoice$|^invoice\b|^bill\s*to|^page\s', re.I)


def _after_label(lines, label_re, value_re, flags=re.I, accept=None):
    """Find 'Label: value' on one line, or the value on the line below."""
    lab = re.compile(label_re, flags)
    val = re.compile(value_re, flags)
    for i, line in enumerate(lines):
        for m in lab.finditer(line):
            rest = line[m.end():].lstrip(' :#-.\t')
            vm = val.match(rest)
            if vm and (accept is None or accept(vm.group(0))):
                return vm.group(0).strip(), line
            # stacked layout: the value sits on the next line
            if i + 1 < len(lines):
                vm = val.match(lines[i + 1].strip())
                if vm and (accept is None or accept(vm.group(0))):
                    return vm.group(0).strip(), lines[i] + " / " + lines[i + 1]
    return None, None


def _field(value, raw=None, source="rules", evidence=None):
    return {"value": value, "raw": raw if raw is not None else value, "source": source, "evidence": evidence}


def match_vendor(lines, vendors):
    """Look for a known vendor name/alias anywhere in the header area, else
    fall back to the first plausible line as the vendor name."""
    head = " ".join(lines[:14])
    nh = norm_name(head)
    best = None
    for v in vendors:
        for name in [v["name"]] + v.get("aliases", []):
            n = norm_name(name)
            if n and n in nh:
                score = len(n)
                if not best or score > best[0]:
                    best = (score, v)
    if best:
        return best[1], best[1]["name"]
    for line in lines[:8]:
        if not SKIP_VENDOR_LINES.match(line.strip()) and re.search(r'[A-Za-z]{3}', line) and len(line) < 60:
            return None, line.split("   ")[0].strip()
    return None, None


def extract_rules(lines):
    f = {}
    text = "\n".join(lines)

    v, ev = _after_label(lines, LABELS["invoice_number"], r'[A-Z0-9][A-Z0-9\-/\. ]{1,22}[A-Z0-9]|[A-Z0-9]{3,}',
                         accept=lambda x: any(ch.isdigit() for ch in x))
    if v:
        v = re.split(r'\s{2,}', v)[0].strip()
        # 'NW 20418' is fine, but stop at obvious label words
        v = re.split(r'\s+(?:date|due|po|page)\b', v, flags=re.I)[0].strip()
        f["invoice_number"] = _field(v, evidence=ev)

    for key in ("invoice_date", "due_date"):
        v, ev = _after_label(lines, LABELS[key], DATE_RE.pattern)
        if v and parse_date(v):
            f[key] = _field(parse_date(v), raw=v, evidence=ev)

    v, ev = _after_label(lines, LABELS["po_number"], r'(?:PO[-\s]?)?\d{4,}', )
    if v:
        f["po_number"] = _field(norm_po(v), raw=v, evidence=ev)
    else:
        m = re.search(r'\bPO[-\s]?\d{4,}\b', text, re.I)
        if m:
            f["po_number"] = _field(norm_po(m.group(0)), raw=m.group(0))

    # tax id of the vendor
    m = re.search(r'(?:tax\s*id|ein|vat\s*(?:no|id)|gstin)\.?\s*[:#]?\s*([0-9]{2}-[0-9]{7}|[A-Z0-9\-]{8,})', text, re.I)
    if m:
        f["vendor_tax_id"] = _field(m.group(1))

    cur = None
    for code, pat in CURRENCY_HINTS:
        if re.search(pat, text):
            cur = code
            break
    if cur:
        f["currency"] = _field(cur)

    m = re.search(r'\bnet\s*(\d{1,3})\b', text, re.I)
    if m:
        f["payment_terms"] = _field(f"Net {m.group(1)}", raw=m.group(0))

    # money block
    total = None
    for pat in TOTAL_LABELS:
        for line in reversed(lines):
            if re.search(pat, line, re.I) and not re.search(SUBTOTAL, line, re.I):
                toks = money_tokens(line)
                if toks:
                    total = (toks[-1][1], line)
                    break
        if total:
            break
    if total:
        f["total"] = _field(total[0], evidence=total[1])

    for line in lines:
        if re.search(SUBTOTAL, line, re.I):
            toks = money_tokens(line)
            if toks:
                f["subtotal"] = _field(toks[-1][1], evidence=line)
                break

    embedded = re.search(r'incl(?:ud(?:e|es|ing|ed)|usive|\.)?\s*(?:of\s*)?(?:\d+(?:\.\d+)?\s*%\s*)?(?:sales\s*)?(?:tax|vat|gst)', text, re.I)
    for line in lines:
        if TAX_LINE.search(line) and not TAX_EXCLUDE.search(line) and not (embedded and 'incl' in line.lower()):
            toks = money_tokens(line)
            rate = re.search(r'(\d+(?:\.\d+)?)\s*%', line)
            if toks and "total" not in line.lower():
                f["tax_amount"] = _field(toks[-1][1], evidence=line)
                if rate:
                    f["tax_rate"] = _field(float(rate.group(1)))
                break
    if embedded:
        rate = re.search(r'(\d+(?:\.\d+)?)\s*%', embedded.group(0) + " " + text[max(0, embedded.start() - 12):embedded.end() + 12])
        f["tax_included"] = _field(True, evidence=embedded.group(0))
        if rate and "tax_rate" not in f:
            f["tax_rate"] = _field(float(rate.group(1)))

    items = parse_line_items(lines)
    return f, items


def parse_line_items(lines):
    """Lines between a 'Description' header and the subtotal/total block."""
    start = None
    for i, line in enumerate(lines):
        if re.search(r'\bdescription\b', line, re.I) and re.search(r'amount|total|price|qty', line, re.I):
            start = i + 1
            break
    if start is None:
        return []
    items = []
    for line in lines[start:]:
        if re.search(r'\b(?:' + SUBTOTAL + r'|total|tax|vat|gst|balance|amount due)\b', line, re.I):
            break
        toks = money_tokens(line)
        if not toks:
            continue
        first_num = re.search(r'\s{2,}|\s\d', line)
        desc = line[:first_num.start()].strip() if first_num else line
        amount = toks[-1][1]
        qty = None
        m = re.search(r'\s(\d+(?:\.\d+)?)\s{2,}', line)
        if m:
            qty = float(m.group(1))
        items.append({"description": desc, "qty": qty,
                      "unit_price": toks[-2][1] if len(toks) > 1 else None, "amount": amount})
    return items


def ground(value, kind, lines):
    """Is an LLM-supplied value actually written in the document?"""
    text = "\n".join(lines)
    if value in (None, "", "null"):
        return False
    if kind == "total":
        v = parse_money(value)
        return v is not None and any(abs(t[1] - v) < 0.005 for l in lines for t in money_tokens(l))
    if kind in ("invoice_date", "due_date"):
        iso = parse_date(str(value))
        if not iso:
            return False
        return any(parse_date(m.group(0)) == iso for m in DATE_RE.finditer(text))
    squeeze = lambda s: re.sub(r'[^a-z0-9]', '', str(s).lower())
    return squeeze(value) in squeeze(text) and len(squeeze(value)) >= 3
