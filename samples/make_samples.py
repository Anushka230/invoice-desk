"""Builds the demo invoices. Run from the project root:
    .venv/Scripts/python samples/make_samples.py
Dates are relative to today so the 'invoice is too old' rule doesn't trip."""
import json
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

OUT = Path(__file__).resolve().parent
TODAY = date.today()
W, H = letter
BILL_TO = ["Calder & Reyes Manufacturing", "400 Harbor Way, Suite 12", "Tacoma, WA 98402"]


def d(days_ago):
    return TODAY - timedelta(days=days_ago)


def money(v, sym="$"):
    return f"{sym}{v:,.2f}"


def draw_invoice(spec, path):
    c = canvas.Canvas(str(path), pagesize=letter)
    st = spec["style"]
    f, fb = st.get("font", "Helvetica"), st.get("bold", "Helvetica-Bold")
    v = spec["vendor"]
    y = H - 60
    c.setFont(fb, 17)
    c.drawString(50, y, v["name"])
    c.setFont(f, 9)
    for line in v["address"]:
        y -= 13
        c.drawString(50, y, line)
    if v.get("tax_id"):
        y -= 13
        c.drawString(50, y, f"{st.get('taxid_label', 'Tax ID')}: {v['tax_id']}")

    c.setFont(fb, 22)
    c.drawRightString(W - 50, H - 62, st["title"])

    fmt = st["date_fmt"]
    meta = []
    if spec.get("inv_no"):
        meta.append((st["num_label"], spec["inv_no"]))
    if spec.get("inv_date"):
        meta.append((st["date_label"], spec["inv_date"].strftime(fmt)))
    if spec.get("due_date"):
        meta.append((st["due_label"], spec["due_date"].strftime(fmt)))
    if spec.get("po"):
        meta.append((st["po_label"], spec["po"]))

    top = H - 150
    if st.get("stacked"):
        yy = top
        for lab, val in meta:
            c.setFont(f, 8)
            c.setFillGray(0.4)
            c.drawString(50, yy, lab)
            c.setFillGray(0)
            c.setFont(fb, 11)
            yy -= 14
            c.drawString(50, yy, val)
            yy -= 20
        bill_y = top
        bx = 330
    else:
        yy = H - 90
        for lab, val in meta:
            c.setFont(f, 10)
            c.drawString(W - 230, yy, f"{lab}")
            c.setFont(fb, 10)
            c.drawString(W - 140, yy, val)
            yy -= 15
        bill_y = top - 30
        bx = 50
    c.setFont(fb, 9)
    c.drawString(bx, bill_y, "Bill To")
    c.setFont(f, 10)
    for i, line in enumerate(BILL_TO):
        c.drawString(bx, bill_y - 14 * (i + 1), line)

    y = min(bill_y - 80, (top - 20 - 34 * len(meta)) if st.get("stacked") else bill_y - 80)
    if spec.get("re"):
        c.setFont(fb, 10)
        c.drawString(50, y + 12, f"Re: {spec['re']}")
        y -= 12

    # items table
    cols = (50, 330, 400, W - 50)
    c.setFont(fb, 9)
    c.setFillGray(0.92)
    c.rect(48, y - 4, W - 96, 16, stroke=0, fill=1)
    c.setFillGray(0)
    c.drawString(cols[0] + 2, y, "Description")
    c.drawString(cols[1], y, "Qty")
    c.drawString(cols[2], y, "Unit price")
    c.drawRightString(cols[3] - 2, y, "Amount")
    y -= 20
    c.setFont(f, 10)
    for desc, qty, unit, amt in spec["items"]:
        c.drawString(cols[0] + 2, y, desc)
        if qty is not None:
            c.drawString(cols[1], y, str(qty))
        if unit is not None:
            c.drawString(cols[2], y, money(unit))
        c.drawRightString(cols[3] - 2, y, money(amt))
        y -= 17
    y -= 6
    c.line(330, y + 10, W - 50, y + 10)

    sub = round(sum(i[3] for i in spec["items"]), 2)
    rate = spec.get("tax_rate", 0)
    mode = spec.get("tax_mode", "separate")
    tax = round(sub * rate / 100, 2) if mode == "separate" else 0
    total = round(sub + tax, 2)
    lines = []
    if mode == "separate":
        lines.append((st.get("sub_label", "Subtotal"), money(sub), False))
        if rate:
            lines.append((f"{st.get('tax_label', 'Sales Tax')} ({rate:g}%)", money(tax), False))
        lines.append((st["total_label"], money(total), True))
    else:  # embedded in the price
        lines.append((f"Total (incl. {rate:g}% tax)", money(total), True))
    for lab, val, bold in lines:
        c.setFont(fb if bold else f, 11 if bold else 10)
        c.drawString(340, y, lab)
        c.drawRightString(W - 52, y, val)
        y -= 17
    spec["_total"] = total

    y -= 22
    c.setFont(f, 9)
    for line in spec.get("footer", []):
        c.drawString(50, y, line)
        y -= 13
    c.showPage()
    c.save()
    return total


def scanify(pdf_path, out_path):
    """Rasterise the page, add a bit of skew/blur/JPEG grain, wrap it back into an image-only PDF."""
    doc = fitz.open(pdf_path)
    pix = doc[0].get_pixmap(matrix=fitz.Matrix(2.2, 2.2))
    img = Image.open(BytesIO(pix.tobytes("png"))).convert("L")
    img = img.rotate(0.7, resample=Image.BICUBIC, expand=False, fillcolor=255)
    img = img.filter(ImageFilter.GaussianBlur(0.6))
    buf = BytesIO()
    img.save(buf, "JPEG", quality=62)
    out = fitz.open()
    page = out.new_page(width=W, height=H)
    page.insert_image(page.rect, stream=buf.getvalue())
    out.save(out_path)


NW = {"name": "Northwind Industrial Supply Ltd", "address": ["1180 Rail Spur Road", "Portland, OR 97209"], "tax_id": "83-1204417"}
BP = {"name": "Bluepeak Logistics LLC", "address": ["77 Dockside Avenue", "Seattle, WA 98134"], "tax_id": "47-3318820"}
MO = {"name": "Meridian Office Solutions Inc", "address": ["2300 Commerce Parkway", "Boise, ID 83702"], "tax_id": "52-9071134"}
KC = {"name": "Kestrel Cloud Services Inc", "address": ["500 Market Street, Floor 9", "San Francisco, CA 94105"], "tax_id": "61-4420981"}
HF = {"name": "Harlow & Finch Consulting", "address": ["14 Mercer Lane", "Portland, OR 97204"], "tax_id": "36-7765102"}
TP = {"name": "Tandem Print Works", "address": ["9 Foundry Court", "Spokane, WA 99201"], "tax_id": "20-5538146"}
OJ = {"name": "Orion Janitorial Co", "address": ["31 Birch Street", "Tacoma, WA 98405"]}

S_NW = dict(title="INVOICE", num_label="Invoice No:", date_label="Invoice Date:", due_label="Due Date:", po_label="PO Number:",
            total_label="Total Due", date_fmt="%d %b %Y")
S_BP = dict(title="INVOICE", num_label="INVOICE NUMBER", date_label="INVOICE DATE", due_label="PAYMENT DUE", po_label="PURCHASE ORDER",
            total_label="Balance Due", date_fmt="%Y-%m-%d", stacked=True, taxid_label="EIN")
S_MO = dict(title="INVOICE", num_label="Invoice #:", date_label="Date:", due_label="Due:", po_label="PO:",
            total_label="Total Due", date_fmt="%b %d, %Y", font="Times-Roman", bold="Times-Bold")
S_KC = dict(title="TAX INVOICE", num_label="Inv #:", date_label="Date:", due_label="Pay by:", po_label="Your Ref:",
            total_label="Amount Due", date_fmt="%m/%d/%Y", tax_label="Sales Tax")
S_HF = dict(title="INVOICE", num_label="Invoice Number:", date_label="Date:", due_label="Due Date:", po_label="PO:",
            total_label="Total Payable", date_fmt="%d %B %Y", tax_label="GST", font="Helvetica")
S_TP = dict(title="INVOICE", num_label="Invoice No.:", date_label="Invoice Date:", due_label="Due Date:", po_label="Order No.:",
            total_label="Total", date_fmt="%d-%b-%Y", font="Courier", bold="Courier-Bold")
S_OJ = dict(title="INVOICE", num_label="Invoice No:", date_label="Date:", due_label="Due Date:", po_label="PO:",
            total_label="Total Due", date_fmt="%d %b %Y")

N30 = ["Payment terms: Net 30. Please quote the invoice number with your payment."]

SAMPLES = [
    dict(file="01_northwind_clean.pdf", title="Clean invoice, exact PO match", expect="APPROVE",
         exercises="Happy path. Itemised, tax shown separately, PO cited.",
         spec=dict(vendor=NW, style=S_NW, inv_no="NW-20418", inv_date=d(9), due_date=d(9) + timedelta(days=30), po="PO-10231", tax_rate=8,
                   items=[("Safety gloves (case of 12)", 40, 120, 4800), ("Steel fastener kit, M8", 25, 180, 4500), ("Hi-vis vest, class 2", 50, 62, 3100)],
                   footer=N30)),
    dict(file="02_kestrel_small_variance.pdf", title="A little over the PO", expect="APPROVE",
         exercises="Amount is $180 (0.75%) over the PO. Inside the 1% tolerance, approved with a note.",
         spec=dict(vendor=KC, style=S_KC, inv_no="KC-7781", inv_date=d(12), due_date=d(12) + timedelta(days=30), po="PO-10263", tax_rate=0,
                   items=[("Annual cloud hosting subscription", 1, 24000, 24000), ("Bandwidth overage, October", 1, 180, 180)], footer=N30)),
    dict(file="03_kestrel_over_tolerance.pdf", title="Over tolerance, under the reject line", expect="REVIEW",
         exercises="3.5% over the PO because of an unapproved support uplift. A person decides.",
         spec=dict(vendor=KC, style=S_KC, inv_no="KC-7802", inv_date=d(8), due_date=d(8) + timedelta(days=30), po="PO-10266", tax_rate=0,
                   items=[("Monitoring and support add-on", 1, 4800, 4800), ("Priority support uplift", 1, 168, 168)], footer=N30)),
    dict(file="04_bluepeak_split_1.pdf", title="Split PO: first invoice", expect="APPROVE",
         exercises="EDGE CASE: PO-10244 is $30,000 and the vendor bills in pieces. This is piece one ($18,000).",
         spec=dict(vendor=BP, style=S_BP, inv_no="BL-2231", inv_date=d(30), due_date=d(30) + timedelta(days=30), po="PO-10244", tax_rate=0,
                   items=[("Freight, October lanes", 1, 11000, 11000), ("Warehousing, October-November", 1, 7000, 7000)], footer=N30)),
    dict(file="05_bluepeak_split_2.pdf", title="Split PO: second invoice", expect="APPROVE",
         exercises="EDGE CASE: remaining balance is exactly $12,000, so this settles the PO.",
         spec=dict(vendor=BP, style=S_BP, inv_no="BL-2268", inv_date=d(5), due_date=d(5) + timedelta(days=30), po="PO-10244", tax_rate=0,
                   items=[("Freight, November lanes", 1, 8200, 8200), ("Warehousing, December", 1, 3800, 3800)], footer=N30)),
    dict(file="06_bluepeak_overbill.pdf", title="Split PO: one invoice too many", expect="REJECT",
         exercises="EDGE CASE: PO-10244 is already fully billed. Vendor sends another $4,500.",
         spec=dict(vendor=BP, style=S_BP, inv_no="BL-2290", inv_date=d(2), due_date=d(2) + timedelta(days=30), po="PO-10244", tax_rate=0,
                   items=[("Expedited freight surcharge", 1, 4500, 4500)], footer=N30)),
    dict(file="07_meridian_scanned.pdf", title="Scanned image, no text layer", expect="APPROVE", scan=True,
         exercises="EDGE CASE: the PDF is a photo of a page. Goes through OCR, and low confidence would be flagged.",
         spec=dict(vendor=MO, style=S_MO, inv_no="MO-5530", inv_date=d(6), due_date=d(6) + timedelta(days=30), po="PO-10257", tax_rate=10,
                   items=[("Height adjustable desk, walnut", 8, 1200, 9600)], footer=N30)),
    dict(file="08_harlow_no_po.pdf", title="No PO number on the invoice", expect="REVIEW",
         exercises="EDGE CASE: PO is implied. Matched by vendor, amount and wording, then confirmed by a person.",
         spec=dict(vendor=HF, style=S_HF, inv_no="HF-0091", inv_date=d(4), due_date=d(4) + timedelta(days=30), po=None, tax_rate=5,
                   re="Q4 strategy workshop engagement",
                   items=[("Strategy workshop facilitation, Q4", 1, 4500, 4500), ("Written report and recommendations", 1, 1500, 1500)], footer=N30)),
    dict(file="09_northwind_resent.pdf", title="Same invoice sent again", expect="REJECT",
         exercises="EDGE CASE: the vendor resends 01 as a 'reminder', number reformatted (NW 20418). Different file, same invoice.",
         spec=dict(vendor=NW, style=S_NW, inv_no="NW 20418", inv_date=d(9), due_date=d(9) + timedelta(days=30), po="PO-10231", tax_rate=8,
                   items=[("Safety gloves (case of 12)", 40, 120, 4800), ("Steel fastener kit, M8", 25, 180, 4500), ("Hi-vis vest, class 2", 50, 62, 3100)],
                   footer=["REMINDER: this invoice is still unpaid.", "Payment terms: Net 30."])),
    dict(file="10_tandem_missing_info.pdf", title="No invoice number, no date", expect="HOLD",
         exercises="Required fields are missing. Process holds and drafts a note to the vendor instead of guessing.",
         spec=dict(vendor=TP, style=S_TP, inv_no=None, inv_date=None, due_date=None, po="PO-10284", tax_rate=8,
                   items=[("Product catalogue 2027, 2000 units", None, None, 3200)], footer=["Thank you for your business."])),
    dict(file="11_orion_unknown_vendor.pdf", title="Vendor not on the approved list", expect="REJECT",
         exercises="Vendor isn't in the master. Rejected and pointed to onboarding.",
         spec=dict(vendor=OJ, style=S_OJ, inv_no="OJ-1187", inv_date=d(7), due_date=d(7) + timedelta(days=14), po=None, tax_rate=0,
                   items=[("Office cleaning, November", 1, 1240, 1240)], footer=["Payment terms: Net 14."])),
    dict(file="12_tandem_tax_included.pdf", title="Tax baked into one price", expect="APPROVE",
         exercises="Single bundled line, tax only mentioned as 'incl. 8%'. Net is backed out and checked against the PO.",
         spec=dict(vendor=TP, style=S_TP, inv_no="TP-3302", inv_date=d(3), due_date=d(3) + timedelta(days=30), po="PO-10284", tax_rate=8, tax_mode="embedded",
                   items=[("Product catalogue 2027, 2000 units", None, None, 3456)], footer=["Prices include 8% tax.", "Payment terms: Net 30."])),
]


def main():
    manifest = []
    for s in SAMPLES:
        path = OUT / s["file"]
        if s.get("scan"):
            tmp = OUT / "_tmp.pdf"
            draw_invoice(s["spec"], tmp)
            scanify(tmp, path)
            tmp.unlink()
        else:
            draw_invoice(s["spec"], path)
        manifest.append({k: s[k] for k in ("file", "title", "expect", "exercises")})
        print("wrote", s["file"])
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
