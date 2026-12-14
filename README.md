# Invoice Desk

Take a vendor invoice (PDF or scan), work out what it is, match it to a purchase order, and end with one of
four outcomes — approve, review, hold or reject — plus the reasons. Built for the PS-1 case study.

## Running it

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python samples\make_samples.py     # only needed if you want to regenerate the test PDFs
.venv\Scripts\python app.py
```

Then open http://127.0.0.1:5057

- **Process** page: upload an invoice or run one of the twelve test invoices.
- **Run view**: each stage shows up as it executes, with what it found. Same page replays old runs.
- **Dashboard**: counts, money by outcome, every run, and how much of each PO has been approved so far.

`pytest` runs all twelve samples through the real pipeline (OCR included) and checks the outcome of each.

Optional: if Ollama is running with `llama3.2:3b`, it's used as a fallback when the rules can't find a required field.
Nothing else needs it.

## How a run works

1. **Intake**: save the file, hash it.
2. **Read**: pull the text layer from the PDF. If a page has no text it's a scan, so render it and OCR it
   (RapidOCR, runs locally). Low OCR confidence is flagged.
3. **Extract**: rule-based field finding (labels vary a lot between vendors, and the value is sometimes on
   the next line). If invoice number, date or total is still missing, ask the local model, but only keep an
   answer if it can be found word-for-word in the document. Otherwise the field stays missing.
4. **Identify vendor** against the vendor master.
5. **Match PO**: use the PO on the invoice if there is one. If not, score the vendor's open POs on
   amount fit and wording overlap.
6. **Validate**: required fields, vendor approved, tax ID, arithmetic, dates, duplicates, PO open,
   currency, amount against remaining PO balance, tax rate.
7. **Decide**: the worst impact among the checks wins (reject > hold > review > approve), and the reasons
   listed are the checks that caused it. Hold and reject can also draft a note to the vendor.

The decision logic is plain code on purpose. The model never decides anything; an AP person has to be able to
see why something was rejected and a model's opinion isn't a reason.

## Rules (data/rules.json)

| Rule | Value |
|---|---|
| Amount tolerance | within 1% of what's left on the PO: approve |
| Review band | 1–5% over: a person decides. Over 5%: reject |
| Under-billing | PO doesn't allow partial billing and the invoice is lower: review |
| Inferred PO | needs 70% confidence and a 15 point lead over the runner-up, then still goes to review |
| Invoice age | older than 120 days, or dated in the future: review |
| Duplicates | same file, or same vendor + invoice number (ignoring dashes/spaces/leading zeros): reject. Same vendor + amount + date with a different number: review |
| Unapproved or suspended vendor | reject |

## The edge cases I chose

1. **Split PO** (04, 05, 06). PO-10244 is $30,000 and the vendor bills it in pieces. The balance is tracked
   across approved invoices: $18,000 and $12,000 go through, the next $4,500 is rejected because nothing is left.
2. **Scanned invoice** (07). Image-only PDF, goes through OCR. Fields are checked the same way afterwards.
3. **Implied PO** (08). No PO number on the page. Matched on vendor, amount and wording, then routed to a
   person rather than auto-approved, because a wrong guess means paying against the wrong budget.
4. **Resent invoice** (09). Vendor sends the same invoice again as a "reminder" with the number written
   differently (`NW 20418` vs `NW-20418`). Different file, same invoice, rejected.

Also in the set: a small overage inside tolerance (02), a larger overage that needs a person (03), missing
invoice number and date (10, held and a note drafted), an unknown vendor (11), and tax baked into one price (12).

## Demo order

Run them 01 to 12 from a clean slate (Dashboard → Reset demo data). The split-PO case and the duplicate
case depend on what has already been approved, so running 06 before 04 gives a different answer, as it should.
Each stage waits a third of a second before it starts so you can see it happen; set `stage_pause_s` to 0 in
`data/rules.json` to turn that off.

## What it doesn't do

- Multi-page invoices are read, but line items are only parsed from the first table.
- The PO file is a CSV. No ERP connection, no approvals chain beyond the one review step.
- Amounts in different currencies are flagged, not converted.
- Extraction rules were tuned on the vendor layouts in `samples/`. A new vendor layout may need a label added in `triage/extract.py`.
