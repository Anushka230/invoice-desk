# Demo script

Before recording or the interview: close Chrome tabs and anything heavy (OCR and the local model both need RAM),
start the app, open Dashboard, click **Reset demo data**, then open the Process page.

## 5-minute video (rough timing)

**0:00 – Problem (20s).** AP gets invoices as PDFs, someone matches each to a PO by hand. Tired person, Friday afternoon, expensive mistakes.
I built something that reads the invoice, matches it, and ends with a decision it can explain.

**0:20 – Happy path (60s).** Run **01 Clean invoice**. Talk through the stages as they tick over: text layer read, fields found
(point at the source), vendor matched, PO found, ten checks, approve. Open the dashboard tile and the PO balance bar.

**1:20 – Split PO (60s).** Run **04**, then **05**, then **06**. PO is $30,000 and the vendor bills in pieces. 04 leaves $12,000,
05 settles it, 06 is rejected because nothing is left. Show the drafted note to the vendor on 06.

**2:20 – Scanned invoice (45s).** Run **07**. No text layer, so it falls back to OCR. Show the confidence number and the raw OCR text
under "Text read from the document", then that the same checks run on it.

**3:05 – Implied PO (50s).** Run **08**. No PO number on the page. Show the candidate table (wording and amount scores).
It's a good match but the process won't auto-approve a guess, so it goes to review. Click **Approve invoice** as a reviewer and
show it's logged and the PO balance moves.

**3:55 – Resent invoice (40s).** Run **09**. Same invoice, different file, number written `NW 20418`. Caught as a duplicate.

**4:35 – Close (25s).** Decisions are plain rules in one JSON file, the local model is only a fallback for missing fields and
can't make anything up. Next step would be a real PO feed and an approval chain.

## Live interview order

01 → 04 → 05 → 06 → 07 → 08 (approve it) → 09. Keep 02, 03, 10, 11, 12 in reserve if they ask "what else does it handle?"
(02 tolerance, 03 over tolerance, 10 missing fields, 11 unknown vendor, 12 tax in price).

## Questions to be ready for

- *Why not let the LLM decide?* Needs to be explainable and repeatable; the model only fills gaps and every value is checked against the text.
- *Why does the inferred PO go to a person?* A wrong guess pays the wrong budget. The threshold is a setting (`auto_approve_inferred_po`).
- *What if OCR misreads a number?* Confidence floor flags it, and the arithmetic check (lines vs subtotal vs total) usually exposes it.
- *Assumptions?* See NOTES.md.
- *Limits?* See the end of README.md.
