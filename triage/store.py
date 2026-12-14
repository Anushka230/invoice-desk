import json
import sqlite3
import threading
import time
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "invoices.db"
_lock = threading.Lock()

SCHEMA = """
create table if not exists runs (
    id text primary key,
    created_at real,
    filename text,
    file_hash text,
    status text,            -- running | done | error
    decision text,          -- what the process decided
    final_decision text,    -- after any human action
    vendor_id text,
    vendor_name text,
    invoice_number text,
    invoice_key text,
    invoice_date text,
    total real,
    po_number text,
    duration_ms integer,
    result_json text,
    events_json text,
    audit_json text
);
"""


def conn():
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def init():
    with _lock, conn() as c:
        c.executescript(SCHEMA)


def create_run(run_id, filename, file_hash):
    with _lock, conn() as c:
        c.execute("insert into runs (id, created_at, filename, file_hash, status) values (?,?,?,?, 'running')",
                  (run_id, time.time(), filename, file_hash))


def finish_run(run_id, result, events, duration_ms):
    inv = result.get("invoice", {})
    with _lock, conn() as c:
        c.execute(
            """update runs set status='done', decision=?, final_decision=?, vendor_id=?, vendor_name=?,
               invoice_number=?, invoice_key=?, invoice_date=?, total=?, po_number=?, duration_ms=?,
               result_json=?, events_json=?, audit_json='[]' where id=?""",
            (result["decision"], result["decision"], inv.get("vendor_id"), inv.get("vendor_name"),
             inv.get("invoice_number"), inv.get("invoice_key"), inv.get("invoice_date"), inv.get("total"),
             result.get("po", {}).get("po_number"), duration_ms,
             json.dumps(result), json.dumps(events), run_id))


def fail_run(run_id, message):
    with _lock, conn() as c:
        c.execute("update runs set status='error', decision='ERROR', final_decision='ERROR', result_json=? where id=?",
                  (json.dumps({"error": message}), run_id))


def get_run(run_id):
    with _lock, conn() as c:
        row = c.execute("select * from runs where id=?", (run_id,)).fetchone()
    return dict(row) if row else None


def list_runs(limit=200):
    with _lock, conn() as c:
        rows = c.execute(
            """select id, created_at, filename, status, decision, final_decision, vendor_name, invoice_number,
               total, po_number, duration_ms from runs order by created_at desc limit ?""", (limit,)).fetchall()
    return [dict(r) for r in rows]


def prior_invoices(exclude_id):
    """Earlier runs that could collide with a new invoice."""
    with _lock, conn() as c:
        rows = c.execute(
            """select id, filename, file_hash, vendor_id, invoice_key, invoice_number, invoice_date, total,
               final_decision from runs where status='done' and id != ? and final_decision in
               ('APPROVE','REVIEW')""", (exclude_id,)).fetchall()
    return [dict(r) for r in rows]


def billed_by_po():
    """Money already approved against each PO (gross, from approved runs)."""
    with _lock, conn() as c:
        rows = c.execute("select po_number, sum(total) as billed, count(*) as n from runs "
                         "where final_decision='APPROVE' and po_number is not null group by po_number").fetchall()
    return {r["po_number"]: {"billed": round(r["billed"], 2), "count": r["n"]} for r in rows}


def apply_review(run_id, action, note, who):
    """A person approves or rejects something the process parked for review."""
    run = get_run(run_id)
    if not run or run["final_decision"] != "REVIEW":
        return None
    new = "APPROVE" if action == "approve" else "REJECT"
    audit = json.loads(run["audit_json"] or "[]")
    audit.append({"at": time.time(), "who": who, "action": action, "note": note, "from": "REVIEW", "to": new})
    with _lock, conn() as c:
        c.execute("update runs set final_decision=?, audit_json=? where id=?", (new, json.dumps(audit), run_id))
    return new


def stats():
    with _lock, conn() as c:
        rows = c.execute("select final_decision d, count(*) n, coalesce(sum(total),0) amt from runs "
                         "where status='done' group by final_decision").fetchall()
        avg = c.execute("select avg(duration_ms) a from runs where status='done'").fetchone()["a"]
    return {"by_decision": {r["d"]: {"n": r["n"], "amount": round(r["amt"], 2)} for r in rows},
            "avg_ms": int(avg) if avg else 0}


def reset():
    with _lock, conn() as c:
        c.execute("delete from runs")
