"""Runs the generated sample invoices through the real pipeline against a
scratch database and checks each lands where its manifest says it should."""
import json
from pathlib import Path

import pytest

from triage import pipeline, store

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((ROOT / "samples" / "manifest.json").read_text())


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    store.DB_PATH = tmp_path_factory.mktemp("db") / "test.db"
    store.init()
    out = {}
    for m in MANIFEST:
        rid = m["file"][:2]
        store.create_run(rid, m["file"], "")
        events = list(pipeline.process(str(ROOT / "samples" / m["file"]), m["file"], rid))
        res = events[-1]["result"]
        store.finish_run(rid, res, events[:-1], res["duration_ms"])
        out[m["file"]] = res
    return out


@pytest.mark.parametrize("m", MANIFEST, ids=[m["file"][:2] for m in MANIFEST])
def test_expected_decision(results, m):
    assert results[m["file"]]["decision"] == m["expect"], results[m["file"]]["reasons"]


def test_split_po_tracks_balance(results):
    first = results["04_bluepeak_split_1.pdf"]
    second = results["05_bluepeak_split_2.pdf"]
    third = results["06_bluepeak_overbill.pdf"]
    assert any("12,000.00 would remain" in c["detail"] for c in first["checks"])
    assert any("settles the PO" in c["detail"] for c in second["checks"])
    assert third["email"] is not None and "exceeds PO" in third["email"]["subject"]


def test_duplicate_caught_despite_new_number_format(results):
    dup = results["09_northwind_resent.pdf"]
    assert "dupe" in dup["blocking"]


def test_implied_po_is_inferred_not_trusted(results):
    r = results["08_harlow_no_po.pdf"]
    assert r["po"]["po_number"] == "PO-10270" and r["po"]["mode"] == "inferred"
    assert r["decision"] == "REVIEW"


def test_missing_fields_are_not_invented(results):
    r = results["10_tandem_missing_info.pdf"]
    assert r["invoice"]["invoice_number"] is None and r["invoice"]["invoice_date"] is None
    assert r["email"]["to"] == "office@tandemprint.example"


def test_tax_included_backs_out_net(results):
    r = results["12_tandem_tax_included.pdf"]
    assert r["invoice"]["subtotal"] == 3200.0 and r["invoice"]["tax_amount"] == 256.0


def test_review_override_moves_ledger(results):
    run = store.list_runs()
    rid = next(r["id"] for r in run if r["filename"].startswith("08_"))
    assert store.apply_review(rid, "approve", "confirmed with buyer", "Tester") == "APPROVE"
    assert store.billed_by_po()["PO-10270"]["billed"] == 6300.0
    assert store.apply_review(rid, "reject", "", "Tester") is None   # only REVIEW runs can be actioned
