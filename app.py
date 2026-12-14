import json
import mimetypes
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from flask import Flask, Response, abort, jsonify, render_template, request, send_file

from triage import pipeline, store
from triage.refdata import load_pos, load_rules, load_vendors

ROOT = Path(__file__).resolve().parent
UPLOADS = ROOT / "data" / "uploads"
SAMPLES = ROOT / "samples"
UPLOADS.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
store.init()

LIVE = {}   # run_id -> {"events": [...], "done": bool}
ALLOWED = {".pdf", ".png", ".jpg", ".jpeg"}


def _warm_ocr():
    # first OCR call loads the model (~10s); do it once in the background
    try:
        from triage import reader
        reader._get_ocr()
    except Exception:
        pass


threading.Thread(target=_warm_ocr, daemon=True).start()


def _worker(run_id, path, filename):
    live = LIVE[run_id]
    events = []
    t0 = time.time()
    try:
        result = None
        for ev in pipeline.process(str(path), filename, run_id):
            if ev["type"] == "result":
                result = ev["result"]
                continue
            events.append(ev)
            live["events"].append(ev)
        store.finish_run(run_id, result, events, result["duration_ms"])
        live["events"].append({"type": "result", "result": result})
    except Exception as e:
        app.logger.exception("run %s failed", run_id)
        store.fail_run(run_id, str(e))
        live["events"].append({"type": "error", "message": f"{type(e).__name__}: {e}"})
    finally:
        live["done"] = True


def start_run(src_path, filename):
    run_id = uuid.uuid4().hex[:8]
    ext = Path(filename).suffix.lower()
    dest = UPLOADS / f"{run_id}{ext}"
    shutil.copyfile(src_path, dest)
    from triage import reader
    store.create_run(run_id, filename, reader.file_hash(dest))
    LIVE[run_id] = {"events": [], "done": False}
    threading.Thread(target=_worker, args=(run_id, dest, filename), daemon=True).start()
    return run_id


def _manifest():
    return json.loads((SAMPLES / "manifest.json").read_text())


# ---------- pages ----------

@app.route("/")
def home():
    return render_template("home.html", samples=enumerate(_manifest(), 1), page="home")


@app.route("/runs/<run_id>")
def run_page(run_id):
    if not store.get_run(run_id):
        abort(404)
    return render_template("run.html", run_id=run_id, stages=pipeline.STAGES, page="run")


@app.route("/dashboard")
def dashboard():
    return render_template("dashboard.html", page="dashboard")


# ---------- api ----------

@app.post("/api/runs")
def api_start():
    sample = request.form.get("sample") or (request.get_json(silent=True) or {}).get("sample")
    if sample:
        name = Path(sample).name
        path = SAMPLES / name
        if not path.exists():
            return jsonify(error="unknown sample"), 404
        return jsonify(id=start_run(path, name))
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="no file"), 400
    ext = Path(f.filename).suffix.lower()
    if ext not in ALLOWED:
        return jsonify(error="Upload a PDF, PNG or JPG."), 400
    tmp = UPLOADS / f"_incoming{ext}"
    f.save(tmp)
    try:
        rid = start_run(tmp, re.sub(r"[^\w.\- ]", "_", f.filename))
    finally:
        tmp.unlink(missing_ok=True)
    return jsonify(id=rid)


@app.get("/api/runs")
def api_runs():
    return jsonify(store.list_runs())


@app.get("/api/runs/<run_id>/stream")
def api_stream(run_id):
    row = store.get_run(run_id)
    if not row:
        abort(404)

    def gen():
        live = LIVE.get(run_id)
        if live is None:  # finished earlier, replay from the DB
            evs = json.loads(row["events_json"] or "[]")
            for ev in evs:
                yield f"data: {json.dumps(ev)}\n\n"
            if row["result_json"]:
                res = json.loads(row["result_json"])
                kind = "error" if "error" in res else "result"
                payload = {"type": "error", "message": res["error"]} if kind == "error" else {"type": "result", "result": res}
                yield f"data: {json.dumps(payload)}\n\n"
            yield 'data: {"type":"end"}\n\n'
            return
        sent = 0
        while True:
            evs = live["events"]
            while sent < len(evs):
                yield f"data: {json.dumps(evs[sent])}\n\n"
                sent += 1
            if live["done"] and sent >= len(live["events"]):
                break
            time.sleep(0.1)
        yield 'data: {"type":"end"}\n\n'

    return Response(gen(), mimetype="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/runs/<run_id>")
def api_run(run_id):
    row = store.get_run(run_id)
    if not row:
        abort(404)
    row["result"] = json.loads(row.pop("result_json") or "null")
    row.pop("events_json", None)
    row["audit"] = json.loads(row.pop("audit_json") or "[]")
    return jsonify(row)


@app.get("/api/runs/<run_id>/file")
def api_file(run_id):
    for p in UPLOADS.glob(f"{run_id}.*"):
        return send_file(p, mimetype=mimetypes.guess_type(p.name)[0])
    abort(404)


@app.post("/api/runs/<run_id>/review")
def api_review(run_id):
    body = request.get_json(force=True)
    if body.get("action") not in ("approve", "reject"):
        return jsonify(error="action must be approve or reject"), 400
    new = store.apply_review(run_id, body["action"], (body.get("note") or "").strip(), (body.get("who") or "AP reviewer").strip())
    if not new:
        return jsonify(error="This run isn't waiting for review."), 409
    return jsonify(final_decision=new)


@app.get("/api/dashboard")
def api_dashboard():
    pos = load_pos()
    billed = store.billed_by_po()
    ledger = []
    vendors = {v["id"]: v["name"] for v in load_vendors()}
    for po in pos.values():
        b = billed.get(po["po_number"], {"billed": 0.0, "count": 0})
        ledger.append({"po_number": po["po_number"], "vendor": vendors.get(po["vendor_id"]), "description": po["description"],
                       "total": po["total_amount"], "billed": b["billed"], "invoices": b["count"], "status": po["status"]})
    return jsonify(stats=store.stats(), ledger=ledger, runs=store.list_runs())


@app.post("/api/reset")
def api_reset():
    store.reset()
    LIVE.clear()
    for p in UPLOADS.glob("*"):
        p.unlink(missing_ok=True)
    return jsonify(ok=True)


@app.get("/api/samples")
def api_samples():
    return jsonify(_manifest())


if __name__ == "__main__":
    import os
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5057)), debug=False, threaded=True)
