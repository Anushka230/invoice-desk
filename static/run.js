const runId = window.RUN_ID;
const outcome = $('#outcome');
let finalResult = null;

api('/api/runs/' + runId).then(r => {
  $('#runTitle').textContent = r.filename;
  const url = `/api/runs/${runId}/file`;
  $('#docWrap').innerHTML = /\.(png|jpe?g)$/i.test(r.filename)
    ? `<img src="${url}" alt="invoice">`
    : `<iframe src="${url}#toolbar=0&navpanes=0" title="invoice"></iframe>`;
});

const renderers = {
  read(d) {
    const lines = d.lines || [];
    const extra = d.method === 'ocr' ? ` (OCR, ${(d.confidence * 100).toFixed(0)}% confidence)` : '';
    return `<details class="more"><summary>Text read from the document${extra}</summary>
      <div class="ocr-text">${esc(lines.join('\n'))}</div></details>`;
  },
  extract(d) {
    const rows = (d.fields || []).map(f => {
      if (f.value === null) return `<tr><td>${f.label}</td><td class="miss">not found</td></tr>`;
      const shown = (f.key === 'subtotal' || f.key === 'tax_amount' || f.key === 'total') ? money(f.value) : esc(f.value);
      const src = f.source === 'llm' ? '<span class="src llm">local model</span>' : f.source === 'derived' ? '<span class="src">derived</span>' : '';
      return `<tr><td>${f.label}</td><td>${shown}${src}</td></tr>`;
    }).join('');
    let items = '';
    if ((d.line_items || []).length) {
      items = `<table class="items"><tr><th>Line item</th><th class="r">Qty</th><th class="r">Unit</th><th class="r">Amount</th></tr>` +
        d.line_items.map(i => `<tr><td>${esc(i.description)}</td><td class="r">${i.qty ?? ''}</td><td class="r">${i.unit_price != null ? money(i.unit_price) : ''}</td><td class="r">${money(i.amount)}</td></tr>`).join('') + '</table>';
    }
    const note = d.derived_tax ? '<p class="muted" style="font-size:13px;margin:8px 0 0">Tax was included in the price, so subtotal and tax were backed out from the stated rate.</p>' : '';
    return `<details class="more" open><summary>Extracted fields</summary><table class="kv">${rows}</table>${items}${note}</details>`;
  },
  po(d) {
    let html = '';
    if (d.po) {
      const p = d.po, pct = p.total_amount ? Math.min(100, p.billed / p.total_amount * 100) : 0;
      html += `<table class="kv"><tr><td>PO</td><td>${p.po_number}, ${esc(p.description)}</td></tr>
        <tr><td>PO total</td><td>${money(p.total_amount)}${p.allow_partial ? ' <span class="src">partial billing ok</span>' : ''}</td></tr>
        <tr><td>Already approved</td><td>${money(p.billed)}</td></tr>
        <tr><td>Remaining</td><td>${money(p.remaining)}</td></tr></table>
        <div class="bar" style="margin-top:8px"><i style="width:${pct}%"></i></div>`;
    }
    if ((d.candidates || []).length && d.mode !== 'explicit') {
      html += `<table class="cand"><tr><th>Candidate PO</th><th>Wording</th><th>Amount fit</th><th>Score</th></tr>` +
        d.candidates.map(c => `<tr><td>${c.po_number}<div class="muted">${esc(c.description)}</div></td><td>${(c.wording * 100).toFixed(0)}%</td><td>${(c.amount_fit * 100).toFixed(0)}%</td><td><b>${(c.score * 100).toFixed(0)}%</b></td></tr>`).join('') + '</table>';
    }
    return html ? `<details class="more" open><summary>Match details</summary>${html}</details>` : '';
  },
  checks(d) {
    return `<ul class="checks">` + (d.checks || []).map(c =>
      `<li><i class="dot ${c.status}"></i><div><b>${esc(c.label)}.</b> <span>${esc(c.detail)}</span></div></li>`).join('') + '</ul>';
  },
};

function onStage(ev) {
  const li = $('#st-' + ev.stage);
  if (!li) return;
  li.className = 'stage ' + ev.status;
  $('.stage-sum', li).textContent = ev.summary || '';
  $('.stage-ms', li).textContent = ev.ms != null ? ev.ms + ' ms' : '';
  if (ev.status !== 'running' && renderers[ev.stage]) $('.stage-detail', li).innerHTML = renderers[ev.stage](ev.detail || {});
}

function onResult(res) {
  finalResult = res;
  const d = res.decision.toLowerCase();
  const labels = { approve: 'Approve', review: 'Needs review', hold: 'On hold', reject: 'Reject' };
  const reasonHtml = res.reasons.map(r => `<li>${esc(r)}</li>`).join('');
  let email = '';
  if (res.email) {
    email = `<h3>Draft note to vendor</h3><div class="email"><div class="hdr">To: ${esc(res.email.to || 'vendor')}<br>Subject: ${esc(res.email.subject)}</div>${esc(res.email.body)}</div>`;
  }
  outcome.innerHTML = `<div class="outcome ${d}" id="oc">
    <div class="outcome-top"><div class="label" id="ocLabel">${labels[d]}</div><div class="head">${esc(res.headline)}</div></div>
    <div class="outcome-body">
      <h3>Why</h3><ul>${reasonHtml}</ul>
      <h3>What happens next</h3><p style="margin:0">${esc(res.next_step)}</p>
      ${email}
      <div id="reviewArea"></div>
    </div></div>`;
  $('#runStatus').outerHTML = `<span id="runStatus" class="pill ${d}">${d}</span>`;
  if (d === 'review') showReview();
  loadAudit();
}

function showReview() {
  $('#reviewArea').innerHTML = `<h3>Reviewer action</h3>
    <div class="review-box">
      <input id="who" placeholder="Your name" value="">
      <textarea id="note" rows="2" placeholder="Note (optional), e.g. confirmed with the buyer"></textarea>
      <div class="btns"><button class="btn approve" data-a="approve">Approve invoice</button><button class="btn reject" data-a="reject">Reject invoice</button></div>
      <p class="err" id="rerr"></p>
    </div>`;
  $$('.review-box button').forEach(b => b.addEventListener('click', async () => {
    try {
      await api(`/api/runs/${runId}/review`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: b.dataset.a, note: $('#note').value, who: $('#who').value }) });
      location.reload();
    } catch (e) { $('#rerr').textContent = e.message; }
  }));
}

async function loadAudit() {
  const r = await api('/api/runs/' + runId);
  if (!r.audit.length) return;
  const a = r.audit[r.audit.length - 1];
  const verb = a.to === 'APPROVE' ? 'approved' : 'rejected';
  $('#reviewArea').innerHTML = `<h3>Reviewer action</h3><p class="audit" style="margin:0"><b style="color:var(--ink)">${esc(a.who)}</b> ${verb} this invoice ${ago(a.at)}${a.note ? ': “' + esc(a.note) + '”' : '.'}</p>`;
  $('#ocLabel').textContent += ` → ${verb} by a person`;
  $('#runStatus').outerHTML = `<span id="runStatus" class="pill ${a.to.toLowerCase()}">${a.to.toLowerCase()}</span><span class="pill note">after review</span>`;
}

const es = new EventSource(`/api/runs/${runId}/stream`);
es.onmessage = m => {
  const ev = JSON.parse(m.data);
  if (ev.type === 'stage') onStage(ev);
  else if (ev.type === 'result') onResult(ev.result);
  else if (ev.type === 'error') {
    outcome.innerHTML = `<div class="outcome reject"><div class="outcome-top"><div class="label">Error</div><div class="head">${esc(ev.message)}</div></div></div>`;
    $('#runStatus').outerHTML = '<span id="runStatus" class="pill error">error</span>';
  } else if (ev.type === 'end') es.close();
};
es.onerror = () => es.close();
