let allRuns = [], filter = 'all';

function tile(cls, n, label, sub) {
  return `<div class="tile ${cls}"><div class="n">${n}</div><div class="l">${label}</div>${sub ? `<div class="s">${sub}</div>` : ''}</div>`;
}

function renderTiles(stats) {
  const g = k => stats.by_decision[k] || { n: 0, amount: 0 };
  const total = Object.values(stats.by_decision).reduce((a, b) => a + b.n, 0);
  $('#tiles').innerHTML =
    tile('', total, 'Invoices processed', stats.avg_ms ? `avg ${secs(stats.avg_ms)} each` : '') +
    tile('approve', g('APPROVE').n, 'Approved', money(g('APPROVE').amount)) +
    tile('review', g('REVIEW').n, 'Waiting for a person', money(g('REVIEW').amount)) +
    tile('hold', g('HOLD').n, 'On hold', 'waiting on vendor') +
    tile('reject', g('REJECT').n, 'Rejected', money(g('REJECT').amount));
}

function renderRuns() {
  const rows = allRuns.filter(r => filter === 'all' || r.final_decision === filter);
  $('#emptyRuns').hidden = rows.length > 0;
  $('#runRows').innerHTML = rows.map(r => {
    const reviewed = r.decision !== r.final_decision && r.decision === 'REVIEW';
    const outcome = r.status === 'running' ? '<span class="pill running">running</span>'
      : r.status === 'error' ? '<span class="pill error">error</span>'
      : pill(r.final_decision) + (reviewed ? '<span class="pill note">reviewed</span>' : '');
    return `<tr onclick="location.href='/runs/${r.id}'">
      <td class="muted">${ago(r.created_at)}</td>
      <td><b>${esc(r.invoice_number || '(none)')}</b><div class="muted" style="font-size:12px">${esc(r.filename)}</div></td>
      <td>${esc(r.vendor_name || '–')}</td>
      <td class="r">${money(r.total)}</td>
      <td>${esc(r.po_number || '–')}</td>
      <td>${outcome}</td>
      <td class="r">${secs(r.duration_ms)}</td></tr>`;
  }).join('');
}

function renderLedger(ledger) {
  $('#ledger').innerHTML = ledger.map(p => {
    const pct = Math.min(100, p.total ? p.billed / p.total * 100 : 0);
    return `<div class="ledger-row ${p.status !== 'open' ? 'closed' : ''}">
      <div class="t"><b>${p.po_number}</b><span>${money(p.billed)} / ${money(p.total)}</span></div>
      <div class="d">${esc(p.vendor)}, ${esc(p.description)}${p.status !== 'open' ? ' (closed)' : ''}</div>
      <div class="bar"><i style="width:${pct}%"></i></div></div>`;
  }).join('');
}

async function load() {
  const d = await api('/api/dashboard');
  allRuns = d.runs;
  renderTiles(d.stats);
  renderRuns();
  renderLedger(d.ledger);
}

$$('#filters button').forEach(b => b.addEventListener('click', () => {
  $$('#filters button').forEach(x => x.classList.remove('on'));
  b.classList.add('on');
  filter = b.dataset.f;
  renderRuns();
}));
$('#reset').addEventListener('click', async () => {
  if (!confirm('Delete all runs and start from a clean slate?')) return;
  await api('/api/reset', { method: 'POST' });
  load();
});
load();
setInterval(load, 4000);
