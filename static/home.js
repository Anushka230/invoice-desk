const fileInput = $('#file'), drop = $('#drop'), go = $('#go'), err = $('#err');
let picked = null;

function pick(f) {
  picked = f;
  $('#dropTitle').textContent = f ? f.name : 'Choose a file or drop it here';
  go.disabled = !f;
}
fileInput.addEventListener('change', () => pick(fileInput.files[0]));
['dragover', 'dragenter'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', ev => { if (ev.dataTransfer.files[0]) pick(ev.dataTransfer.files[0]); });

go.addEventListener('click', async () => {
  err.textContent = '';
  go.disabled = true;
  const fd = new FormData();
  fd.append('file', picked);
  try {
    const { id } = await api('/api/runs', { method: 'POST', body: fd });
    location.href = '/runs/' + id;
  } catch (e) { err.textContent = e.message; go.disabled = false; }
});

$$('.run-sample').forEach(b => b.addEventListener('click', async () => {
  b.disabled = true;
  try { await startSample(b.dataset.file); } catch (e) { b.disabled = false; alert(e.message); }
}));

api('/api/runs').then(runs => {
  if (!runs.length) return;
  $('#recent').innerHTML = runs.slice(0, 6).map(r => `
    <a class="row" href="/runs/${r.id}">
      <div class="what"><div>${esc(r.vendor_name || r.filename)}</div><small>${esc(r.invoice_number || r.filename)} · ${ago(r.created_at)}</small></div>
      ${r.status === 'running' ? '<span class="pill running">running</span>' : pill(r.final_decision)}
    </a>`).join('');
});
