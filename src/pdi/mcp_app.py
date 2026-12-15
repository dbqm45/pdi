"""Karta zatwierdzenia szkicu decyzji jako MCP App (TODO.md: „Karta zatwierdzenia decyzji jako MCP App”).

Rozszerzenie MCP Apps (`io.modelcontextprotocol/ui`, specyfikacja stabilna 2026-01-26, SEP-1865): narzędzie
`present_decision_draft` wskazuje w `_meta.ui.resourceUri` zasób `ui://`, który host (Claude, VS Code, …) renderuje
w rozmowie. Przyciski karty wołają narzędzia przez hosta: zatwierdzenie i odrzucenie są widoczne tylko dla karty
(`_meta.ui.visibility: ["app"]`), więc model nie zatwierdzi szkicu sam — zgoda wymaga kliknięcia człowieka, jak
w konsoli (§2 `docs/14-pdi-standalone.md`). Zgoda dotyczy identyfikatora szkicu i skrótu jego treści.

Klient bez MCP Apps (brak rozszerzenia w capabilities żądania) nie widzi narzędzi karty wcale: inaczej pokazałby je
modelowi jako zwykłe narzędzia. Dostaje dotychczasową ścieżkę: link do konsoli w wyniku `present_decision_draft`.
"""

from __future__ import annotations

DRAFT_CARD_URI = "ui://pdi/decision-draft.html"
APP_ONLY_TOOLS = frozenset({"approve_decision_draft", "reject_decision_draft"})

# Jeden dokument HTML bez zewnętrznych zasobów (domyślne CSP hosta: tylko 'self' i skrypt w dokumencie). Dane ze
# szkicu trafiają na stronę wyłącznie przez textContent — szkic pisze model, więc nigdy nie jest HTML-em.
DRAFT_CARD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Decision draft</title>
<style>
  :root { color-scheme: light dark; --fg: #16181b; --muted: #666b73; --line: #dcdfe3; --bg: #fff; --ok: #198754;
    --bad: #d92d2d; --accent: #2563eb; }
  @media (prefers-color-scheme: dark) { :root { --fg: #eceef1; --muted: #9aa0a6; --line: #33373d; --bg: #16181b; } }
  body { margin: 0; padding: 14px 16px; font: 14px/1.5 system-ui, sans-serif; color: var(--fg); background: var(--bg); }
  h1 { font-size: 15px; margin: 0 0 4px; }
  .id { color: var(--muted); font-size: 12px; font-family: ui-monospace, monospace; }
  h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin: 14px 0 4px; }
  ul { margin: 0; padding-left: 18px; }
  .tag { font-size: 11px; border: 1px solid var(--line); border-radius: 4px; padding: 0 5px; margin-left: 6px;
    color: var(--muted); }
  .actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 16px; }
  button { font: inherit; padding: 6px 12px; border-radius: 6px; border: 1px solid var(--line); background: none;
    color: var(--fg); cursor: pointer; }
  button.primary { background: var(--ok); border-color: var(--ok); color: #fff; }
  button:disabled { opacity: .5; cursor: default; }
  textarea { width: 100%; box-sizing: border-box; margin-top: 8px; font: inherit; min-height: 60px;
    border: 1px solid var(--line); border-radius: 6px; padding: 6px; background: none; color: var(--fg); }
  .status { margin-top: 12px; font-weight: 600; }
  .status.ok { color: var(--ok); } .status.bad { color: var(--bad); }
  [hidden] { display: none !important; }
</style>
</head>
<body>
<div id="wait">Waiting for the draft…</div>
<main id="card" hidden>
  <h1 id="statement"></h1>
  <div class="id" id="ident"></div>
  <h2>Why</h2><p id="why" style="margin:0"></p>
  <section id="optionsBox" hidden><h2>Options</h2><ul id="options"></ul></section>
  <section id="assumptionsBox" hidden><h2>Assumptions</h2><ul id="assumptions"></ul></section>
  <section id="evidenceBox" hidden><h2>Evidence</h2><ul id="evidence"></ul></section>
  <section id="consequencesBox" hidden><h2>Consequences</h2><ul id="consequences"></ul></section>
  <section id="similarBox" hidden><h2>Similar decisions in force</h2><ul id="similar"></ul>
    <p class="id">Same thing decided before? Replace it or record alongside in the pdi console draft page.</p></section>
  <div class="actions" id="actions">
    <button class="primary" id="approve">Approve and record</button>
    <button id="revise">Ask for changes</button>
    <button id="reject">Reject</button>
  </div>
  <div id="noteBox" hidden>
    <textarea id="note" maxlength="1000"></textarea>
    <div class="actions"><button id="send">Send</button><button id="cancel">Cancel</button></div>
  </div>
  <div class="status" id="status"></div>
</main>
<script>
(() => {
  let nextId = 1;
  const pending = new Map();
  let draft = null;
  let noteMode = null;
  const $ = (id) => document.getElementById(id);
  const post = (msg) => window.parent.postMessage({ jsonrpc: '2.0', ...msg }, '*');
  const request = (method, params) => new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject });
    post({ id, method, params });
  });
  const notify = (method, params) => post({ method, params });
  const size = () => notify('ui/notifications/size-changed', { width: document.body.scrollWidth, height: document.body.scrollHeight });
  const text = (v) => (v === undefined || v === null ? '' : String(v));

  function fill(listId, boxId, items, line) {
    const list = $(listId);
    list.textContent = '';
    for (const item of items || []) {
      const li = document.createElement('li');
      const [main, tag] = line(item);
      li.textContent = main;
      if (tag) { const s = document.createElement('span'); s.className = 'tag'; s.textContent = tag; li.appendChild(s); }
      list.appendChild(li);
    }
    $(boxId).hidden = !(items && items.length);
  }

  function show(result) {
    const data = result && result.structuredContent;
    if (!data || !data.draft_id || !data.sha256) return;
    draft = data;
    const d = data.draft || {};
    $('statement').textContent = text(d.statement);
    $('ident').textContent = `${data.draft_id} · ${text(d.kind)} · sha256 ${data.sha256.slice(0, 12)}…` + (data.supersedes ? ` · supersedes ${data.supersedes}` : '');
    $('why').textContent = text(d.why);
    fill('options', 'optionsBox', d.options, (o) => [`${text(o.option)}${o.note ? ` — ${text(o.note)}` : ''}`, o.chosen ? 'chosen' : '']);
    fill('assumptions', 'assumptionsBox', d.assumptions, (a) => [`${text(a.statement)} (invalid if: ${text(a.invalidated_if)})`, a.load_bearing ? 'load-bearing' : '']);
    fill('evidence', 'evidenceBox', d.evidence, (e) => [text(e.text), e.epistemic_status]);
    fill('consequences', 'consequencesBox', d.consequences, (c) => [text(c.text), c.effect]);
    fill('similar', 'similarBox', data.similar, (x) => [`${text(x.id)} — ${text(x.statement)}`, text(x.decided_at)]);
    $('wait').hidden = true;
    $('card').hidden = false;
    size();
  }

  function status(message, kind) {
    $('status').textContent = message;
    $('status').className = `status ${kind || ''}`;
    size();
  }

  function done() {
    for (const b of document.querySelectorAll('button')) b.disabled = true;
    $('noteBox').hidden = true;
  }

  async function call(name, args) {
    const res = await request('tools/call', { name, arguments: args });
    if (res && res.isError) throw new Error(((res.content || [])[0] || {}).text || `${name} failed`);
    return res;
  }

  function tellModel(message) {
    request('ui/update-model-context', { content: [{ type: 'text', text: message }] }).catch(() => {});
  }

  $('approve').onclick = async () => {
    done();
    status('Approving…');
    try {
      await call('approve_decision_draft', { draft_id: draft.draft_id, sha256: draft.sha256 });
      const rec = await call('record_decision', { draft_id: draft.draft_id, sha256: draft.sha256 });
      const id = (rec.structuredContent || {}).id || '';
      status(`Recorded ${id}`, 'ok');
      tellModel(`The person approved ${draft.draft_id} in the card and it was recorded as ${id}. Do not call record_decision again.`);
    } catch (err) {
      status(err.message, 'bad');
    }
  };

  function ask(mode, placeholder) {
    noteMode = mode;
    $('note').value = '';
    $('note').placeholder = placeholder;
    $('noteBox').hidden = false;
    $('note').focus();
    size();
  }
  $('revise').onclick = () => ask('revise', 'What should change in the draft?');
  $('reject').onclick = () => ask('reject', 'Why is the draft rejected? (goes back to the assistant)');
  $('cancel').onclick = () => { $('noteBox').hidden = true; size(); };
  $('send').onclick = async () => {
    const note = $('note').value.trim();
    if (!note) return;
    if (noteMode === 'revise') {
      done();
      await request('ui/message', { role: 'user', content: { type: 'text', text: `Please revise draft ${draft.draft_id}: ${note}` } }).catch(() => {});
      status('Sent to the assistant');
      return;
    }
    done();
    try {
      await call('reject_decision_draft', { draft_id: draft.draft_id, sha256: draft.sha256, reason: note });
      status('Rejected', 'bad');
      tellModel(`The person rejected ${draft.draft_id}: ${note}`);
    } catch (err) {
      status(err.message, 'bad');
    }
  };

  window.addEventListener('message', (event) => {
    if (event.source !== window.parent) return;
    const msg = event.data;
    if (!msg || msg.jsonrpc !== '2.0') return;
    if (msg.id !== undefined && pending.has(msg.id) && !msg.method) {
      const p = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) p.reject(new Error(msg.error.message || 'error')); else p.resolve(msg.result);
      return;
    }
    if (msg.method === 'ui/notifications/tool-result') show(msg.params);
    if (msg.method === 'ui/resource-teardown' && msg.id !== undefined) post({ id: msg.id, result: {} });
  });

  request('ui/initialize', { protocolVersion: '2026-01-26', appInfo: { name: 'pdi-decision-draft', version: '1' }, appCapabilities: {} })
    .then(() => { notify('ui/notifications/initialized', {}); size(); })
    .catch(() => {});
})();
</script>
</body>
</html>
"""
