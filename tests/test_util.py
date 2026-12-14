from triage.util import parse_money, parse_date, norm_invoice_no, norm_name, norm_po


def test_money_formats():
    assert parse_money("$1,234.50") == 1234.5
    assert parse_money("1.234,56") == 1234.56
    assert parse_money("12,000") == 12000.0
    assert parse_money("abc") is None


def test_dates():
    assert parse_date("14 Nov 2026") == "2026-11-14"
    assert parse_date("Dec 08,2026") == "2026-12-08"
    assert parse_date("11/14/2026") == "2026-11-14"
    assert parse_date("14/11/2026") == "2026-11-14"   # 14 can't be a month
    assert parse_date("2026-11-14") == "2026-11-14"
    assert parse_date("not a date") is None


def test_invoice_number_key():
    assert norm_invoice_no("NW-20418") == norm_invoice_no("NW 20418") == norm_invoice_no("nw20418")
    assert norm_invoice_no("INV-0042") == norm_invoice_no("inv 42")
    assert norm_invoice_no("A-100") != norm_invoice_no("A-1000")


def test_names_and_po():
    assert norm_name("Harlow & Finch Consulting") == norm_name("Harlow and Finch consulting")
    assert norm_name("Acme Ltd.") == norm_name("ACME Limited")
    assert norm_po("po 10244") == "PO-10244"
