const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

function esc(s) {
  return String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}
function money(v) {
  if (v === null || v === undefined) return '–';
  return '$' + Number(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
function pill(decision) {
  const d = (decision || '').toLowerCase();
  return `<span class="pill ${d}">${d || '?'}</span>`;
}
function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return 'just now';
  if (s < 3600) return Math.floor(s / 60) + ' min ago';
  if (s < 86400) return Math.floor(s / 3600) + ' h ago';
  return new Date(ts * 1000).toLocaleDateString();
}
function secs(ms) { return ms == null ? '–' : (ms / 1000).toFixed(ms < 10000 ? 1 : 0) + 's'; }
async function api(url, opts) {
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
async function startSample(file) {
  const fd = new FormData();
  fd.append('sample', file);
  const { id } = await api('/api/runs', { method: 'POST', body: fd });
  location.href = '/runs/' + id;
}
