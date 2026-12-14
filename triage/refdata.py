import csv
import os
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"


def load_rules():
    cfg = json.loads((DATA / "rules.json").read_text())
    if os.environ.get("TRIAGE_NO_LLM"):
        cfg["llm"]["enabled"] = False
    if os.environ.get("TRIAGE_FAST"):
        cfg["stage_pause_s"] = 0
    return cfg


def load_vendors():
    return json.loads((DATA / "vendors.json").read_text())


def load_pos():
    out = {}
    with open(DATA / "purchase_orders.csv", newline="") as f:
        for r in csv.DictReader(f):
            r["net_amount"] = float(r["net_amount"])
            r["tax_rate"] = float(r["tax_rate"])
            r["total_amount"] = float(r["total_amount"])
            r["allow_partial"] = r["allow_partial"].strip().lower() == "yes"
            out[r["po_number"]] = r
    return out
