import re
from datetime import datetime, date

MONEY_RE = re.compile(r'(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+\.\d{2}|\d{1,3}(?:,\d{3})+)(?![\w])')

DATE_FORMATS = [
    "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%b %d %Y",
    "%Y-%m-%d", "%d-%b-%Y", "%d.%m.%Y", "%Y/%m/%d",
]

DATE_PATTERNS = [
    r'\d{1,2}\s+[A-Za-z]{3,9}\.?,?\s+\d{4}',
    r'[A-Za-z]{3,9}\.?\s*\d{1,2},?\s*\d{4}',
    r'\d{4}-\d{2}-\d{2}',
    r'\d{1,2}/\d{1,2}/\d{4}',
    r'\d{1,2}-[A-Za-z]{3}-\d{4}',
    r'\d{1,2}\.\d{1,2}\.\d{4}',
]
DATE_RE = re.compile('|'.join(f'(?:{p})' for p in DATE_PATTERNS))

NAME_NOISE = {"ltd", "limited", "llc", "inc", "incorporated", "co", "corp", "corporation",
              "company", "the", "and", "pvt", "plc", "gmbh"}


def parse_money(text):
    """'$1,234.50' -> 1234.5. Returns None if there is nothing usable."""
    if text is None:
        return None
    s = re.sub(r'[^\d.,]', '', str(text))
    if not s:
        return None
    if ',' in s and '.' in s:
        if s.rfind(',') > s.rfind('.'):      # 1.234,56
            s = s.replace('.', '').replace(',', '.')
        else:
            s = s.replace(',', '')
    elif ',' in s:
        head, _, tail = s.rpartition(',')
        s = head.replace(',', '') + '.' + tail if len(tail) == 2 else s.replace(',', '')
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def money_tokens(line):
    """All money-looking numbers in a line, as (raw, value)."""
    out = []
    for m in MONEY_RE.finditer(line):
        v = parse_money(m.group(1))
        if v is not None:
            out.append((m.group(1), v))
    return out


def parse_date(text):
    """Returns an ISO string or None. Slash dates are read as US (m/d/y)
    unless the first number can't be a month."""
    if not text:
        return None
    t = re.sub(r'\s+', ' ', text.strip().rstrip('.,'))
    t = re.sub(r',(?=\S)', ', ', t)
    t = re.sub(r'^([A-Za-z]{3,9}\.?)(\d)', r'\1 \2', t)
    m = re.fullmatch(r'(\d{1,2})/(\d{1,2})/(\d{4})', t)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        mo, d = (a, b) if a <= 12 else (b, a)
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            return None
    t = t.replace('Sept', 'Sep')
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(t, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def norm_name(name):
    words = re.sub(r'[^a-z0-9 ]', ' ', (name or '').lower().replace('&', ' and ')).split()
    return ' '.join(w for w in words if w not in NAME_NOISE)


def norm_invoice_no(s):
    """INV-0042, 'inv 42' and 'INV 0042' should all collapse to the same key."""
    s = re.sub(r'[^A-Z0-9]', '', (s or '').upper())
    return re.sub(r'(?<=\D)0+(?=\d)', '', s)


def norm_po(s):
    if not s:
        return None
    digits = re.sub(r'\D', '', s)
    return f'PO-{digits}' if digits else None


def tokens(text):
    stop = {"the", "and", "for", "of", "to", "a", "in", "on", "with", "per", "services", "service", "re"}
    return {w for w in re.findall(r'[a-z0-9]+', (text or '').lower()) if len(w) > 1 and w not in stop}


def fmt_money(v, cur="USD"):
    if v is None:
        return "-"
    sym = {"USD": "$", "EUR": "€", "GBP": "£"}.get(cur, "")
    return f"{sym}{v:,.2f}"
