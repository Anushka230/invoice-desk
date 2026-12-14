import json
import requests


def available(cfg):
    if not cfg.get("enabled"):
        return False
    try:
        r = requests.get(cfg["url"] + "/api/tags", timeout=1.5)
        names = [m["name"] for m in r.json().get("models", [])]
        return any(n.startswith(cfg["model"].split(":")[0]) for n in names)
    except Exception:
        return False


def fill_missing(lines, missing, cfg):
    """Ask the local model for only the fields we couldn't find. Returns a dict
    of whatever it claims; the caller still has to verify each value."""
    wanted = {
        "invoice_number": "the invoice number exactly as printed",
        "invoice_date": "the invoice issue date as printed",
        "due_date": "the payment due date as printed",
        "total": "the final amount payable, digits only",
        "vendor": "name of the company issuing the invoice",
    }
    spec = {k: wanted[k] for k in missing if k in wanted}
    prompt = (
        "You read vendor invoices. Below is the text of one invoice.\n"
        "Return JSON with exactly these keys. Use null if the document does not "
        "contain the value. Do not guess or invent anything.\n"
        f"Keys: {json.dumps(spec)}\n\nINVOICE TEXT:\n" + "\n".join(lines[:80])
    )
    body = {"model": cfg["model"], "stream": False, "format": "json",
            "messages": [{"role": "user", "content": prompt}],
            "options": {"temperature": 0, "num_predict": 200}}
    r = requests.post(cfg["url"] + "/api/chat", json=body, timeout=cfg.get("timeout_s", 90))
    if r.status_code != 200:
        raise RuntimeError(r.json().get('error', r.text)[:140])
    return json.loads(r.json()["message"]["content"])
