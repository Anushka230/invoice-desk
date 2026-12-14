# Assumptions and notes

Things I decided without being able to ask.

- "Billed so far" on a PO only counts invoices that were approved (by the process or by a reviewer).
  Invoices waiting in review don't reserve any of the balance, otherwise one stuck invoice would block the others.
- Amounts are compared on the gross total (tax included) against the PO's gross total, since that's what gets paid.
  If tax is baked into the price I work the net back out from the rate to check line items.
- A PO number that doesn't exist goes to review, not reject, since it's usually a typo.
- No PO at all and no good guess: review. Plenty of legitimate invoices (utilities, subscriptions) have no PO.
- Slash dates are read as US month/day unless the first number is above 12.
- The vendor email address comes from the vendor master, never from the invoice, because the invoice is the thing being checked.
- Rules are in one JSON file so a finance person could change a threshold without touching code.

## Things that bit me

- Stacked layouts (label on one line, value underneath) with a "Bill To" block beside them put the wrong text
  right after the label. Invoice number came back as "Bill To". Fixed by requiring a digit in the number and
  trying the next line when the same-line value looks wrong.
- OCR drops spaces ("Dec 08,2026", "TotalDue"), so date and label patterns can't assume whitespace.
- A small local model will happily invent an invoice number. That's why anything it returns has to be found in the text.
- Duplicate detection on the raw invoice number misses `NW 20418` vs `NW-20418`. Numbers are normalised first.
