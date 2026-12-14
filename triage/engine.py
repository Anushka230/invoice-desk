"""The business rules: PO matching, validation checks, and the final call."""
from datetime import date, datetime
from .util import tokens, fmt_money

ORDER = {"approve": 0, "review": 1, "hold": 2, "reject": 3}


def check(cid, label, status, detail, impact=None):
    return {"id": cid, "label": label, "status": status, "detail": detail, "impact": impact}


# ---------- PO matching ----------

def remaining(po, billed):
    return round(po["total_amount"] - billed.get(po["po_number"], {}).get("billed", 0.0), 2)


def amount_fit(total, rem, po):
    if rem <= 0:
        return 0.0
    if po["allow_partial"] and total <= rem:
        return 1.0
    return max(0.0, 1 - abs(total - rem) / rem)


def infer_po(invoice, vendor, pos, billed, cfg):
    """No PO number on the invoice: score this vendor's open POs on how well
    the amount and wording line up."""
    inv_tokens = tokens(" ".join(i["description"] for i in invoice["line_items"]) + " " + invoice.get("_text", ""))
    cands = []
    for po in pos.values():
        if vendor is None or po["vendor_id"] != vendor["id"] or po["status"] != "open":
            continue
        rem = remaining(po, billed)
        if rem <= 0:
            continue
        po_tokens = tokens(po["description"])
        overlap = len(po_tokens & inv_tokens) / len(po_tokens) if po_tokens else 0
        fit = amount_fit(invoice["total"], rem, po) if invoice.get("total") else 0
        cands.append({"po_number": po["po_number"], "score": round(0.55 * fit + 0.45 * overlap, 3),
                      "amount_fit": round(fit, 2), "wording": round(overlap, 2), "description": po["description"]})
    cands.sort(key=lambda c: -c["score"])
    return cands


def match_po(invoice, vendor, pos, billed, cfg):
    """Returns dict: mode (explicit|inferred|ambiguous|none|not_found|wrong_vendor), po, candidates."""
    num = invoice.get("po_number")
    if num:
        po = pos.get(num)
        if not po:
            cands = infer_po(invoice, vendor, pos, billed, cfg)
            return {"mode": "not_found", "po": None, "candidates": cands[:3], "confidence": None}
        if vendor and po["vendor_id"] != vendor["id"]:
            return {"mode": "wrong_vendor", "po": po, "candidates": [], "confidence": None}
        return {"mode": "explicit", "po": po, "candidates": [], "confidence": 1.0}
    cands = infer_po(invoice, vendor, pos, billed, cfg)
    if not cands:
        return {"mode": "none", "po": None, "candidates": [], "confidence": None}
    top = cands[0]
    margin = top["score"] - (cands[1]["score"] if len(cands) > 1 else 0)
    if top["score"] >= cfg["min_infer_confidence"] and margin >= cfg["infer_margin"]:
        return {"mode": "inferred", "po": pos[top["po_number"]], "candidates": cands[:3], "confidence": top["score"]}
    return {"mode": "ambiguous", "po": None, "candidates": cands[:3], "confidence": top["score"]}


# ---------- checks ----------

def run_checks(inv, vendor, match, billed, prior, cfg, today=None):
    today = today or date.today()
    out = []
    if inv.get("_read_error"):
        out.append(check("readable", "Document is readable", "fail", "The file couldn't be read: " + inv["_read_error"], "hold"))
        return out  # nothing else is meaningful on an empty extraction
    conf = inv.get("_ocr_conf")
    if conf is not None:
        if conf < cfg["ocr_min_confidence"]:
            out.append(check("ocr", "Scan quality", "warn", f"OCR confidence {conf:.0%} is below the {cfg['ocr_min_confidence']:.0%} floor, so values may be misread.", "review"))
        else:
            out.append(check("ocr", "Scan quality", "pass", f"OCR confidence {conf:.0%}."))
    missing = [k for k in cfg["required_fields"] if not inv.get(k if k != "vendor" else "vendor_name")]
    names = {"vendor": "vendor name", "invoice_number": "invoice number", "invoice_date": "invoice date", "total": "total amount"}
    if missing:
        out.append(check("required", "Required fields present", "fail",
                         "Missing: " + ", ".join(names[m] for m in missing), "hold"))
    else:
        out.append(check("required", "Required fields present", "pass", "Vendor, invoice number, date and total all found."))

    # vendor
    if vendor is None:
        out.append(check("vendor", "Vendor is approved", "fail",
                         f"'{inv.get('vendor_name') or 'unknown'}' is not in the approved vendor list.", "reject"))
    elif vendor["status"] != "approved":
        out.append(check("vendor", "Vendor is approved", "fail",
                         f"{vendor['name']} is currently {vendor['status']}.", "reject"))
    else:
        out.append(check("vendor", "Vendor is approved", "pass", f"Matched {vendor['name']} ({vendor['id']})."))
        tid = inv.get("vendor_tax_id")
        if tid and tid != vendor["tax_id"]:
            out.append(check("taxid", "Vendor tax ID matches", "warn",
                             f"Invoice shows {tid}, vendor master has {vendor['tax_id']}.", "review"))
        elif tid:
            out.append(check("taxid", "Vendor tax ID matches", "pass", f"{tid} agrees with vendor master."))

    # arithmetic
    tol = cfg["arithmetic_tolerance"]
    sub, tax, total = inv.get("subtotal"), inv.get("tax_amount"), inv.get("total")
    problems = []
    if sub is not None and tax is not None and total is not None and abs(sub + tax - total) > tol:
        problems.append(f"subtotal {sub:,.2f} + tax {tax:,.2f} = {sub + tax:,.2f}, but total is {total:,.2f}")
    items = inv.get("line_items") or []
    if items and sub is not None:
        s = round(sum(i["amount"] for i in items), 2)
        basis, label = (total, "total (tax included in prices)") if inv.get("tax_derived") and total else (sub, "subtotal")
        if abs(s - basis) > tol:
            problems.append(f"line items add up to {s:,.2f}, {label} says {basis:,.2f}")
    if problems:
        out.append(check("arith", "Invoice adds up", "warn", "; ".join(problems), "review"))
    elif total is not None:
        what = "subtotal + tax = total" if sub is not None and tax is not None else "no subtotal/tax split to cross-check" if sub is None else "line items agree with subtotal"
        out.append(check("arith", "Invoice adds up", "pass" if sub is not None else "info", what.capitalize() + "."))

    # dates
    d = inv.get("invoice_date")
    if d:
        idate = datetime.strptime(d, "%Y-%m-%d").date()
        age = (today - idate).days
        if age < 0:
            out.append(check("dates", "Dates look sane", "warn", f"Invoice is dated {-age} days in the future.", "review"))
        elif age > cfg["max_invoice_age_days"]:
            out.append(check("dates", "Dates look sane", "warn", f"Invoice is {age} days old (limit {cfg['max_invoice_age_days']}).", "review"))
        elif inv.get("due_date") and inv["due_date"] < d:
            out.append(check("dates", "Dates look sane", "warn", "Due date is before the invoice date.", "review"))
        else:
            out.append(check("dates", "Dates look sane", "pass", f"Dated {age} days ago" + (f", due {inv['due_date']}." if inv.get("due_date") else ".")))

    # duplicates
    dup = find_duplicate(inv, vendor, prior)
    if dup and dup["kind"] in ("same_file", "same_number"):
        out.append(check("dupe", "Not a duplicate", "fail", dup["detail"], "reject"))
    elif dup:
        out.append(check("dupe", "Not a duplicate", "warn", dup["detail"], "review"))
    else:
        out.append(check("dupe", "Not a duplicate", "pass", "No earlier invoice with the same number, file, or vendor+amount+date."))

    # PO
    po, mode = match["po"], match["mode"]
    if mode == "explicit":
        out.append(check("po", "PO found and belongs to vendor", "pass", f"{po['po_number']}: {po['description']}."))
    elif mode == "inferred":
        out.append(check("po", "PO found and belongs to vendor", "warn",
                         f"No PO number on the invoice. Best match is {po['po_number']} ({po['description']}) "
                         f"at {match['confidence']:.0%} confidence, next best is well behind.",
                         None if cfg["auto_approve_inferred_po"] else "review"))
    elif mode == "ambiguous":
        c = ", ".join(f"{x['po_number']} ({x['score']:.0%})" for x in match["candidates"])
        out.append(check("po", "PO found and belongs to vendor", "warn",
                         f"No PO number on the invoice and no single clear match. Candidates: {c}.", "review"))
    elif mode == "not_found":
        out.append(check("po", "PO found and belongs to vendor", "fail",
                         f"Invoice cites {inv.get('po_number')} which is not in the PO file.", "review"))
    elif mode == "wrong_vendor":
        out.append(check("po", "PO found and belongs to vendor", "fail",
                         f"{po['po_number']} was issued to a different vendor.", "reject"))
    else:
        out.append(check("po", "PO found and belongs to vendor", "fail",
                         "No PO number on the invoice and this vendor has no open PO with balance left.", "review"))

    if po and mode in ("explicit", "inferred"):
        out.extend(po_checks(inv, po, billed, cfg))
    return out


def po_checks(inv, po, billed, cfg):
    out = []
    if po["status"] != "open":
        out.append(check("po_open", "PO is open", "fail", f"{po['po_number']} is {po['status']}.", "reject"))
        return out
    out.append(check("po_open", "PO is open", "pass", f"{po['po_number']} is open."))

    cur = inv.get("currency")
    if cur and cur != po["currency"]:
        out.append(check("currency", "Currency matches PO", "fail", f"Invoice in {cur}, PO in {po['currency']}.", "review"))

    total = inv.get("total")
    if total is None:
        return out
    rem = remaining(po, billed)
    already = round(po["total_amount"] - rem, 2)
    tol, band = cfg["tolerance_pct"], cfg["review_band_pct"]
    ctx = f"PO total {po['total_amount']:,.2f}, already approved {already:,.2f}, remaining {rem:,.2f}."

    if rem <= 0:
        out.append(check("amount", "Amount fits PO balance", "fail",
                         f"PO is already fully billed. {ctx} This invoice adds {total:,.2f} more.", "reject"))
    else:
        diff = total - rem
        pct = diff / rem * 100
        if po["allow_partial"] and total <= rem + 0.005:
            left = round(rem - total, 2)
            note = "this settles the PO" if abs(left) < 0.01 else f"{left:,.2f} would remain after this invoice"
            out.append(check("amount", "Amount fits PO balance", "pass", f"Partial billing allowed; {note}. {ctx}"))
        elif abs(pct) <= tol:
            out.append(check("amount", "Amount fits PO balance", "pass",
                             ("Exact match. " if abs(diff) < 0.005 else f"Off by {diff:+,.2f} ({pct:+.2f}%), inside the {tol:g}% tolerance. ") + ctx))
        elif pct > 0 and pct <= band:
            out.append(check("amount", "Amount fits PO balance", "warn",
                             f"Invoice is {diff:,.2f} ({pct:.1f}%) over what's left on the PO. Over tolerance but within the {band:g}% review band. {ctx}", "review"))
        elif pct > 0:
            out.append(check("amount", "Amount fits PO balance", "fail",
                             f"Invoice is {diff:,.2f} ({pct:.1f}%) over what's left on the PO, past the {band:g}% review band. {ctx}", "reject"))
        else:
            out.append(check("amount", "Amount fits PO balance", "warn",
                             f"Invoice is {-diff:,.2f} ({-pct:.1f}%) under the PO and this PO doesn't allow partial billing. {ctx}", "review"))

    # tax rate against PO (only if the invoice told us)
    r = inv.get("tax_rate")
    if r is not None and abs(r - po["tax_rate"]) > 0.01:
        out.append(check("taxrate", "Tax rate matches PO", "warn", f"Invoice charges {r:g}%, PO was raised at {po['tax_rate']:g}%.", "review"))
    elif r is not None:
        out.append(check("taxrate", "Tax rate matches PO", "pass", f"{r:g}% as on the PO."))
    return out


def find_duplicate(inv, vendor, prior):
    for p in prior:
        if inv.get("file_hash") and p["file_hash"] == inv["file_hash"]:
            return {"kind": "same_file", "detail": f"Identical file to an earlier run ({p['filename']})."}
    if not vendor:
        return None
    for p in prior:
        if p["vendor_id"] != vendor["id"]:
            continue
        if inv.get("invoice_key") and p["invoice_key"] == inv["invoice_key"]:
            return {"kind": "same_number",
                    "detail": f"Invoice number {inv['invoice_number']} was already submitted as {p['invoice_number']} "
                              f"({p['filename']}, {p['final_decision'].lower()})."}
    for p in prior:
        if p["vendor_id"] == vendor["id"] and p["total"] == inv.get("total") and p["invoice_date"] == inv.get("invoice_date") and inv.get("total"):
            return {"kind": "same_amount_date",
                    "detail": f"Same vendor, amount and date as {p['invoice_number']} ({p['filename']}) but a different invoice number."}
    return None


# ---------- decision ----------

def decide(checks, match, inv, vendor):
    worst = "approve"
    for c in checks:
        if c["impact"] and ORDER[c["impact"]] > ORDER[worst]:
            worst = c["impact"]
    decision = worst.upper()
    problems = [c for c in checks if c["impact"] and c["impact"] == worst]
    reasons = [f"{c['label']}: {c['detail']}" for c in problems]
    if decision == "APPROVE":
        noted = [c for c in checks if c["status"] == "warn"]
        reasons = [f"All {len(checks)} checks passed."] + [f"{c['label']}: {c['detail']}" for c in noted]
    return {"decision": decision, "reasons": reasons, "blocking": [c["id"] for c in problems]}


def headline(decision, inv, match, checks):
    t = fmt_money(inv.get("total"), inv.get("currency") or "USD")
    who = inv.get("vendor_name") or "unknown vendor"
    num = inv.get("invoice_number") or "(no number)"
    po = match["po"]["po_number"] if match.get("po") else "no PO"
    if decision == "APPROVE":
        return f"Approve {who} invoice {num} for {t} against {po}."
    if decision == "REVIEW":
        return f"Needs a person: {who} invoice {num} for {t}."
    if decision == "HOLD":
        return f"Hold: {who} invoice can't be assessed until the vendor fills in the gaps."
    return f"Reject: {who} invoice {num} for {t}."


def draft_email(decision, inv, vendor, checks):
    """A message back to the vendor, only where the vendor can actually fix something."""
    to = vendor["email"] if vendor else None
    num = inv.get("invoice_number")
    ref = f"invoice {num}" if num else "your recent invoice"
    by = {c["id"]: c for c in checks}
    if decision == "HOLD" and "required" in by and by["required"]["status"] == "fail":
        need = by["required"]["detail"].replace("Missing: ", "")
        body = (f"Hi,\n\nWe received {ref} but couldn't process it because the following is missing: {need}.\n"
                "Please send a corrected copy and we'll pick it up straight away.\n\nThanks,\nAccounts Payable")
        return {"to": to, "subject": f"Invoice on hold - missing information", "body": body}
    if decision == "REJECT":
        amt = by.get("amount")
        if amt and amt["status"] == "fail":
            body = (f"Hi,\n\nWe can't pay {ref} as submitted. {amt['detail']}\n"
                    "If this is for work outside the PO, please contact your buyer so a change order can be raised. "
                    "Otherwise a credit note for the excess would resolve it.\n\nThanks,\nAccounts Payable")
            return {"to": to, "subject": f"Invoice {num or ''} cannot be paid - exceeds PO", "body": body}
        if "vendor" in by and by["vendor"]["status"] == "fail":
            body = (f"Hi,\n\nWe received {ref} but your company isn't set up as an approved vendor with us yet, "
                    "so we can't pay it. Please complete vendor onboarding with Procurement and resend.\n\nThanks,\nAccounts Payable")
            return {"to": to, "subject": "Invoice received - vendor setup required", "body": body}
    return None
