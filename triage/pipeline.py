"""One invoice in, one decision out. Yields an event per stage so the UI can
show progress while it happens."""
import time
from pathlib import Path

from . import engine, extract, llm, reader, store
from .refdata import load_pos, load_rules, load_vendors
from .util import norm_invoice_no, fmt_money

STAGES = [
    ("intake", "Intake"),
    ("read", "Read document"),
    ("extract", "Extract fields"),
    ("vendor", "Identify vendor"),
    ("po", "Match purchase order"),
    ("checks", "Validate"),
    ("decision", "Decide"),
]

FIELD_LABELS = [
    ("vendor_name", "Vendor"), ("invoice_number", "Invoice no."), ("invoice_date", "Invoice date"),
    ("due_date", "Due date"), ("po_number", "PO reference"), ("subtotal", "Subtotal"),
    ("tax_amount", "Tax"), ("tax_rate", "Tax rate %"), ("total", "Total"), ("currency", "Currency"),
    ("payment_terms", "Terms"), ("vendor_tax_id", "Vendor tax ID"),
]


def _ev(stage, status, summary="", detail=None, ms=None):
    label = dict(STAGES)[stage]
    return {"type": "stage", "stage": stage, "label": label, "status": status,
            "summary": summary, "detail": detail or {}, "ms": ms}


def process(path, filename, run_id):
    cfg = load_rules()
    vendors, pos = load_vendors(), load_pos()
    pause = cfg.get("stage_pause_s", 0)
    t_start = time.time()

    def begin(stage):
        yield _ev(stage, "running")
        if pause:
            time.sleep(pause)

    # 1. intake
    yield from begin("intake")
    t = time.time()
    size = Path(path).stat().st_size
    fhash = reader.file_hash(path)
    yield _ev("intake", "ok", f"{filename}, {size/1024:.0f} KB", {"sha256": fhash[:16] + "…", "bytes": size}, _ms(t))

    # 2. read
    yield from begin("read")
    t = time.time()
    read_error = None
    try:
        doc = reader.read_document(path)
    except Exception as e:
        read_error = f"{type(e).__name__}: {str(e).strip().splitlines()[-1][:160] if str(e).strip() else ''}"
        doc = {"lines": [], "method": "error", "pages": 0, "ocr_confidence": None}
    lines = doc["lines"]
    if read_error:
        yield _ev("read", "fail", f"Couldn't read the document ({read_error}).", {"method": "error", "lines": []}, _ms(t))
    elif doc["method"] == "ocr":
        conf = doc["ocr_confidence"]
        low = conf is not None and conf < cfg["ocr_min_confidence"]
        summary = f"No text layer, scanned image. OCR read {len(lines)} lines at {conf:.0%} average confidence."
        yield _ev("read", "warn" if low else "ok", summary + (" Below the confidence floor." if low else ""),
                  {"method": "ocr", "confidence": conf, "lines": lines}, _ms(t))
    else:
        yield _ev("read", "ok", f"Text layer found. {len(lines)} lines, {doc['pages']} page(s).",
                  {"method": "text", "lines": lines}, _ms(t))

    # 3. extract
    yield from begin("extract")
    t = time.time()
    fields, items = extract.extract_rules(lines)
    vendor, vendor_name = extract.match_vendor(lines, vendors)
    if vendor_name:
        fields["vendor_name"] = {"value": vendor_name, "raw": vendor_name, "source": "rules", "evidence": None}

    need = [k for k in ("invoice_number", "invoice_date", "total") if k not in fields]
    llm_note = None
    if need:
        if llm.available(cfg["llm"]):
            try:
                got = llm.fill_missing(lines, need, cfg["llm"])
                kept, dropped = [], []
                for k in need:
                    val = got.get(k)
                    if val in (None, "", "null"):
                        continue
                    if extract.ground(val, k, lines):
                        if k == "total":
                            fields[k] = {"value": extract.parse_money(val), "raw": str(val), "source": "llm", "evidence": None}
                        elif k.endswith("date"):
                            fields[k] = {"value": extract.parse_date(str(val)), "raw": str(val), "source": "llm", "evidence": None}
                        else:
                            fields[k] = {"value": str(val).strip(), "raw": str(val), "source": "llm", "evidence": None}
                        kept.append(k)
                    else:
                        dropped.append(f"{k}={val!r}")
                llm_note = f"Rules missed {', '.join(need)}. Asked the local model; kept {len(kept)}"
                if dropped:
                    llm_note += f", discarded {len(dropped)} it couldn't ground in the text ({'; '.join(dropped)})"
                llm_note += "."
            except Exception as e:  # model down, timeout, bad JSON
                llm_note = f"Rules missed {', '.join(need)}; the local model call failed ({str(e)[:120] or type(e).__name__}), so they stay missing."
        else:
            llm_note = f"Rules missed {', '.join(need)}. Local model not available, so they stay missing."

    inv = build_invoice(fields, items, vendor, fhash, lines)
    inv["_read_error"] = read_error
    inv["_ocr_conf"] = doc.get("ocr_confidence")
    shown = []
    for key, label in FIELD_LABELS:
        val = inv.get(key)
        if val is None:
            shown.append({"key": key, "label": label, "value": None, "source": None})
        else:
            f = fields.get(key, {})
            shown.append({"key": key, "label": label, "value": val, "source": f.get("source", "derived"),
                          "evidence": f.get("evidence")})
    found = sum(1 for s in shown if s["value"] is not None)
    summary = f"Found {found} of {len(shown)} fields, {len(items)} line item(s)."
    if llm_note:
        summary += " " + llm_note
    miss_req = [k for k in engine_required(cfg) if not inv.get(k)]
    yield _ev("extract", "warn" if miss_req or llm_note else "ok", summary,
              {"fields": shown, "line_items": items, "derived_tax": inv.get("_derived_tax", False)}, _ms(t))

    # 4. vendor
    yield from begin("vendor")
    t = time.time()
    if vendor:
        ok = vendor["status"] == "approved"
        yield _ev("vendor", "ok" if ok else "fail", f"{vendor['name']} ({vendor['id']}), status {vendor['status']}.",
                  {"vendor": vendor}, _ms(t))
    else:
        yield _ev("vendor", "fail", f"'{inv.get('vendor_name') or 'unknown'}' isn't in the vendor master.", {}, _ms(t))

    # 5. PO
    yield from begin("po")
    t = time.time()
    billed = store.billed_by_po()
    match = engine.match_po(inv, vendor, pos, billed, cfg)
    po = match["po"]
    mode_text = {
        "explicit": f"Invoice cites {po['po_number'] if po else ''}; found it." if po else "",
        "inferred": f"No PO on invoice. Inferred {po['po_number'] if po else ''} at {match['confidence']:.0%} confidence." if po else "",
        "ambiguous": "No PO on invoice and no single clear candidate.",
        "none": "No PO on invoice and no open PO with balance for this vendor.",
        "not_found": f"Invoice cites {inv.get('po_number')}, which doesn't exist.",
        "wrong_vendor": f"{po['po_number'] if po else ''} belongs to another vendor.",
    }[match["mode"]]
    po_detail = {"mode": match["mode"], "candidates": match["candidates"], "confidence": match["confidence"]}
    if po:
        rem = engine.remaining(po, billed)
        po_detail["po"] = {**po, "billed": round(po["total_amount"] - rem, 2), "remaining": rem}
    yield _ev("po", "ok" if match["mode"] == "explicit" else "warn", mode_text, po_detail, _ms(t))

    # 6. checks
    yield from begin("checks")
    t = time.time()
    prior = store.prior_invoices(run_id)
    checks = engine.run_checks(inv, vendor, match, billed, prior, cfg)
    bad = [c for c in checks if c["status"] in ("fail", "warn")]
    worst = "fail" if any(c["status"] == "fail" for c in checks) else "warn" if bad else "ok"
    yield _ev("checks", worst, f"{len(checks) - len(bad)} of {len(checks)} checks clean.", {"checks": checks}, _ms(t))

    # 7. decision
    yield from begin("decision")
    t = time.time()
    verdict = engine.decide(checks, match, inv, vendor)
    email = engine.draft_email(verdict["decision"], inv, vendor, checks)
    result = {
        "decision": verdict["decision"],
        "headline": engine.headline(verdict["decision"], inv, match, checks),
        "reasons": verdict["reasons"],
        "blocking": verdict["blocking"],
        "invoice": {k: v for k, v in inv.items() if not k.startswith("_")},
        "checks": checks,
        "po": {"po_number": po["po_number"] if po else None, "mode": match["mode"],
               "confidence": match["confidence"], "candidates": match["candidates"]},
        "email": email,
        "next_step": next_step(verdict["decision"], inv, po),
        "duration_ms": int((time.time() - t_start) * 1000),
    }
    status = {"APPROVE": "ok", "REVIEW": "warn", "HOLD": "warn", "REJECT": "fail"}[verdict["decision"]]
    yield _ev("decision", status, result["headline"], {}, _ms(t))
    yield {"type": "result", "result": result}


def engine_required(cfg):
    return [("vendor_name" if k == "vendor" else k) for k in cfg["required_fields"]]


def next_step(decision, inv, po):
    if decision == "APPROVE":
        due = inv.get("due_date") or (inv.get("payment_terms") or "standard terms")
        return f"Release to payment run. Due {due}."
    if decision == "REVIEW":
        return "Park in the AP review queue. A reviewer confirms or rejects below."
    if decision == "HOLD":
        return "Send the vendor the note below; reprocess when the corrected invoice arrives."
    return "Do not pay. Send the vendor the note below, or log the reason if no vendor reply is needed."


def build_invoice(fields, items, vendor, fhash, lines):
    g = lambda k: fields[k]["value"] if k in fields else None
    inv = {
        "vendor_id": vendor["id"] if vendor else None,
        "vendor_name": g("vendor_name"),
        "invoice_number": g("invoice_number"),
        "invoice_date": g("invoice_date"),
        "due_date": g("due_date"),
        "po_number": g("po_number"),
        "currency": g("currency"),
        "subtotal": g("subtotal"),
        "tax_amount": g("tax_amount"),
        "tax_rate": g("tax_rate"),
        "total": g("total"),
        "payment_terms": g("payment_terms"),
        "vendor_tax_id": g("vendor_tax_id"),
        "line_items": items,
        "file_hash": fhash,
        "_text": " ".join(lines),
    }
    inv["invoice_key"] = norm_invoice_no(inv["invoice_number"]) if inv["invoice_number"] else None
    # tax shown as 'included' in a single total: back out the net
    if g("tax_included") and inv["tax_rate"] and inv["total"] and inv["tax_amount"] is None:
        net = round(inv["total"] / (1 + inv["tax_rate"] / 100), 2)
        inv["subtotal"] = net
        inv["tax_amount"] = round(inv["total"] - net, 2)
        inv["_derived_tax"] = True
        inv["tax_derived"] = True
    return inv


def _ms(t0):
    return int((time.time() - t0) * 1000)
