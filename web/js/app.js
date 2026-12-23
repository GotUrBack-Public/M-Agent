// M-Agent dashboard logic (vanilla JS, no build step).
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

const SEV = ['critical', 'high', 'medium', 'low', 'info'];
const sevClass = (s) => 'sev-' + ({ critical: 'crit', high: 'high', medium: 'med', low: 'low', info: 'info' }[s] || 'info');
const sevVar = (s) => ({ critical: '#b00020', high: '#e65100', medium: '#f9a825', low: '#2e7d32', info: '#546e7a' }[s] || '#546e7a');

const state = { engagements: [], activeEid: localStorage.getItem('eid') || '', modules: [], settings: {}, status: {} };

function toast(msg, kind = '') {
  const t = $('#toast'); t.textContent = msg; t.className = 'toast ' + kind;
  setTimeout(() => t.classList.add('hidden'), 3200);
}

// ---------- navigation ----------
$$('.tab').forEach(tab => tab.addEventListener('click', () => {
  $$('.tab').forEach(t => t.classList.remove('active'));
  tab.classList.add('active');
  $$('.view').forEach(v => v.classList.add('hidden'));
  $('#view-' + tab.dataset.view).classList.remove('hidden');
  onView(tab.dataset.view);
}));

function onView(v) {
  if (v === 'overview') loadOverview();
  if (v === 'modules') loadModules();
  if (v === 'findings') loadFindings();
  if (v === 'skills') { loadSkills(); loadTools(); loadPending(); loadToolkit(); }
  if (v === 'settings') loadSettingsView();
}

// ---------- status / pills ----------
async function refreshStatus() {
  try {
    state.status = await API.get('/status');
    state.settings = state.status.settings || {};
    setPill('#pillOllama', state.status.ollama?.ok, 'LLM');
    setPill('#pillMforce', state.status.mforce?.available, 'MForce');
    setPill('#pillInternet', state.settings['agent.internet_enabled'], 'Net');
    setPill('#pillAdmin', state.settings['privileged.enabled'], 'Admin');
  } catch (e) { toast('status error: ' + e.message, 'bad'); }
}
function setPill(sel, on, label) {
  const p = $(sel); p.className = 'pill ' + (on ? 'on' : 'off');
  p.textContent = label + (on ? ' ✓' : ' ✕');
}

// ---------- engagements ----------
async function refreshEngagements() {
  const d = await API.get('/engagements');
  state.engagements = d.engagements || [];
  const sel = $('#engagementSelect');
  sel.innerHTML = '<option value="">— none —</option>' +
    state.engagements.map(e => `<option value="${esc(e.id)}">${esc(e.name)} (${esc(e.id)})</option>`).join('');
  if (state.engagements.some(e => e.id === state.activeEid)) sel.value = state.activeEid;
  else { state.activeEid = ''; localStorage.removeItem('eid'); }
}
$('#engagementSelect').addEventListener('change', e => {
  state.activeEid = e.target.value; localStorage.setItem('eid', state.activeEid);
  onView($('.tab.active').dataset.view);
});

// new engagement modal
$('#newEngagementBtn').addEventListener('click', () => $('#engModal').classList.remove('hidden'));
$('#engCancel').addEventListener('click', () => $('#engModal').classList.add('hidden'));
$('#engCreate').addEventListener('click', async () => {
  const body = {
    name: $('#engName').value.trim(), client: $('#engClient').value.trim(),
    scope: $('#engScope').value.split('\n').map(s => s.trim()).filter(Boolean),
    authorized_by: $('#engAuthBy').value.trim(), reference: $('#engAuthRef').value.trim(),
  };
  if (!body.name) { $('#engError').textContent = 'name is required'; return; }
  try {
    const eng = await API.post('/engagements', body);
    $('#engModal').classList.add('hidden');
    ['engName', 'engClient', 'engScope', 'engAuthBy', 'engAuthRef'].forEach(i => $('#' + i).value = '');
    $('#engError').textContent = '';
    await refreshEngagements();
    state.activeEid = eng.id; localStorage.setItem('eid', eng.id);
    $('#engagementSelect').value = eng.id;
    toast('engagement created: ' + eng.id, 'ok');
    loadOverview();
  } catch (e) { $('#engError').textContent = e.message; }
});

// ---------- overview ----------
async function loadOverview() {
  const s = state.status;
  $('#statusBox').innerHTML = `
    <div><span>Local model (Ollama)</span><span>${s.ollama?.ok ? 'connected' : 'offline'} · ${esc(s.ollama?.model || '')}</span></div>
    <div><span>MForce engine</span><span>${s.mforce?.available ? 'v' + esc(s.mforce?.version) : 'missing'}</span></div>
    <div><span>Active engagement</span><span>${esc(state.activeEid || '—')}</span></div>
    <div><span>Internet / Admin</span><span>${state.settings['agent.internet_enabled'] ? 'net on' : 'net off'} · ${state.settings['privileged.enabled'] ? 'admin on' : 'admin off'}</span></div>`;
  let counts = { critical: 0, high: 0, medium: 0, low: 0, info: 0 };
  if (state.activeEid) {
    try { counts = (await API.get(`/engagements/${state.activeEid}/findings`)).severity_counts; } catch {}
  }
  $('#sevSummary').innerHTML = SEV.map(s =>
    `<div class="sev-card" style="background:${sevVar(s)}"><span class="n">${counts[s] || 0}</span><span class="l">${s}</span></div>`).join('');
  try {
    const a = (await API.get('/activity?limit=40')).activity;
    $('#activityBox').innerHTML = a.length ? a.map(x =>
      `<div class="a"><time>${esc(x.created_at.replace('T', ' ').replace('+00:00', ''))}</time><span class="kind">${esc(x.kind)}</span><span>${esc(x.summary)}</span></div>`).join('')
      : '<p class="muted">No activity yet.</p>';
  } catch {}
}

// ---------- modules ----------
async function loadModules() {
  if (!state.modules.length) {
    try { state.modules = (await API.get('/modules')).modules; }
    catch (e) { $('#moduleList').innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    const cats = [...new Set(state.modules.map(m => m.category))].sort();
    $('#moduleCategory').innerHTML = '<option value="">all categories</option>' +
      cats.map(c => `<option>${esc(c)}</option>`).join('');
  }
  renderModuleList();
}
['moduleSearch', 'moduleCategory', 'moduleEnabledOnly'].forEach(id =>
  $('#' + id).addEventListener('input', renderModuleList));

function renderModuleList() {
  const q = $('#moduleSearch').value.toLowerCase();
  const cat = $('#moduleCategory').value;
  const enabledOnly = $('#moduleEnabledOnly').checked;
  const hits = state.modules.filter(m =>
    (!cat || m.category === cat) && (!enabledOnly || m.enabled) &&
    (!q || (m.id + m.name + m.category + (m.tags || []).join(' ')).toLowerCase().includes(q)));
  $('#moduleList').innerHTML = hits.map(m => `
    <div class="row" data-id="${esc(m.id)}">
      <div class="r-top"><span class="r-id">${esc(m.id)}</span>
        <span class="badge">${esc(m.risk || '-')}</span></div>
      <div>${esc(m.name)}</div>
      <div class="muted" style="font-size:.75rem">${esc(m.category)} · ${esc(m.permission)}${m.enabled ? '' : ' · disabled'}</div>
    </div>`).join('') || '<p class="muted">No modules match.</p>';
  $$('#moduleList .row').forEach(r => r.addEventListener('click', () => selectModule(r.dataset.id)));
}

async function selectModule(id) {
  let m; try { m = await API.get('/modules/' + id); } catch (e) { return toast(e.message, 'bad'); }
  const opts = m.options || [];
  const optFields = opts.map(o => {
    const isBool = ['true', 'false'].includes(String(o.default).toLowerCase());
    if (isBool) return `<label class="chk"><input type="checkbox" data-opt="${esc(o.name)}" data-bool="1" ${String(o.default).toLowerCase() === 'true' ? 'checked' : ''}> ${esc(o.name)} — <span class="muted">${esc(o.description)}</span></label>`;
    return `<div class="field"><label>${esc(o.name)}${o.required ? ' *' : ''} — <span class="muted">${esc(o.description)}</span></label>
      <input class="input" data-opt="${esc(o.name)}" value="${esc(o.default || '')}"></div>`;
  }).join('');
  $('#moduleDetail').innerHTML = `
    <h2>${esc(m.id)} — ${esc(m.name)}</h2>
    <p class="muted">${esc(m.category)} · ${esc(m.permission)} · risk ${esc(m.risk || '-')}
      · auth ${m.requires_authorization ? 'required' : 'not required'}</p>
    <p>${esc(m.description)}</p>
    ${(m.references || []).map(r => `<div class="muted" style="font-size:.78rem">ref: ${esc(r)}</div>`).join('')}
    <h3>Run</h3>
    <div id="optForm">${optFields || '<p class="muted">No options.</p>'}</div>
    <div class="toolbar"><button id="runModuleBtn" class="btn">Run through gate</button>
      <label class="chk"><input type="checkbox" id="analyzeChk" checked> analyse output into findings</label></div>
    <div id="runResult" class="stream small hidden"></div>`;
  $('#runModuleBtn').addEventListener('click', () => runModule(m.id));
}

async function runModule(id) {
  if (!state.activeEid) return toast('select or create an engagement first', 'bad');
  const options = {};
  $$('#optForm [data-opt]').forEach(el => {
    if (el.dataset.bool) options[el.dataset.opt] = el.checked ? 'true' : 'false';
    else if (el.value.trim()) options[el.dataset.opt] = el.value.trim();
  });
  const box = $('#runResult'); box.classList.remove('hidden'); box.textContent = 'running…';
  try {
    const d = await API.post(`/engagements/${state.activeEid}/run`, { module_id: id, options, analyze: $('#analyzeChk').checked });
    const run = d.run;
    let out = (run.allowed ? '✓ authorized: ' : '✗ refused: ') + esc(run.reason) + '\n';
    if (run.allowed) {
      out += `exit status: ${run.exit_status}\n`;
      out += `findings added: ${d.findings.length}\n`;
      d.findings.forEach(f => out += `  • [${f.severity}] ${f.title} (risk ${f.risk_index}, ${f.category})\n`);
      out += '\n--- output ---\n' + esc(run.output || '(empty)');
    }
    box.innerHTML = out;
    if (run.allowed) toast(`run complete · ${d.findings.length} finding(s)`, 'ok');
    else toast('run refused by gate', 'bad');
  } catch (e) { box.textContent = 'error: ' + e.message; }
}

// ---------- findings ----------
async function loadFindings() {
  const list = $('#findingsList');
  if (!state.activeEid) { list.innerHTML = '<p class="muted">Select an engagement.</p>'; return; }
  for (const [sel, key] of [['#findingSeverity', 'severity'], ['#findingCategory', 'category']]) {
    if ($(sel).options.length <= 1 && key === 'severity')
      $(sel).innerHTML = '<option value="">all severities</option>' + SEV.map(s => `<option>${s}</option>`).join('');
  }
  const sev = $('#findingSeverity').value, cat = $('#findingCategory').value;
  const qs = new URLSearchParams(); if (sev) qs.set('severity', sev); if (cat) qs.set('category', cat);
  let d; try { d = await API.get(`/engagements/${state.activeEid}/findings?` + qs); }
  catch (e) { list.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  // populate category filter from counts
  const catSel = $('#findingCategory');
  if (catSel.options.length <= 1) catSel.innerHTML = '<option value="">all categories</option>' +
    Object.keys(d.category_counts).sort().map(c => `<option>${esc(c)}</option>`).join('');
  for (const fmt of ['Md', 'Html', 'Json'])
    $('#report' + fmt).href = `/api/engagements/${state.activeEid}/report?format=${fmt.toLowerCase()}`;
  list.innerHTML = (d.findings || []).map(f => `
    <div class="finding" style="border-left-color:${sevVar(f.severity)}">
      <h3><span class="risk-badge ${sevClass(f.severity)}">${f.severity.toUpperCase()} · ${f.risk_index}</span> ${esc(f.title)}</h3>
      <div class="riskbar"><i style="width:${f.risk_index * 10}%;background:${sevVar(f.severity)}"></i></div>
      <div class="meta">${esc(f.category)} · target ${esc(f.target || '-')} · module ${esc(f.module || '-')} · ${esc(f.source)} · conf ${esc(f.confidence)}</div>
      <div>${esc(f.description)}</div>
      ${f.recommendation ? `<div class="meta"><b>Fix:</b> ${esc(f.recommendation)}</div>` : ''}
      ${f.evidence ? `<pre>${esc(f.evidence)}</pre>` : ''}
      <div class="toolbar">
        <select class="input" style="width:auto" data-status="${esc(f.id)}">
          ${['open', 'confirmed', 'remediated', 'accepted', 'false-positive'].map(s => `<option ${f.status === s ? 'selected' : ''}>${s}</option>`).join('')}
        </select>
        <button class="btn small ghost" data-del="${esc(f.id)}">Delete</button>
      </div>
    </div>`).join('') || '<p class="muted">No findings yet. Run a module or the agent.</p>';
  $$('#findingsList [data-status]').forEach(sel => sel.addEventListener('change', async () => {
    await API.patch('/findings/' + sel.dataset.status, { status: sel.value }); toast('status updated', 'ok');
  }));
  $$('#findingsList [data-del]').forEach(b => b.addEventListener('click', async () => {
    await API.del('/findings/' + b.dataset.del); loadFindings(); toast('finding deleted', 'ok');
  }));
}
['findingSeverity', 'findingCategory'].forEach(id => $('#' + id).addEventListener('change', loadFindings));

// ---------- agent ----------
$('#agentRun').addEventListener('click', () => {
  if (!state.activeEid) return toast('select or create an engagement first', 'bad');
  const goal = $('#agentGoal').value.trim(); if (!goal) return;
  const box = $('#agentStream'); box.innerHTML = '';
  const add = (html) => { box.insertAdjacentHTML('beforeend', `<div class="ev">${html}</div>`); box.scrollTop = box.scrollHeight; };
  const sock = API.ws('/ws/agent', (ev) => {
    if (ev.type === 'start') add(`<span class="k">▶ start</span> goal: ${esc(ev.goal)} (max ${ev.max_steps} steps, internet ${ev.internet ? 'on' : 'off'})`);
    else if (ev.type === 'thought') add(`<span class="k">step ${ev.step} · ${esc(ev.action)}</span> ${esc(ev.thought)} <span class="muted">${esc(JSON.stringify(ev.args))}</span>`);
    else if (ev.type === 'observation') add(`<span class="muted">↳ ${esc(JSON.stringify(ev.result).slice(0, 500))}</span>`);
    else if (ev.type === 'error') add(`<span style="color:#e5534b">error: ${esc(ev.error)}</span>`);
    else if (ev.type === 'done') { add(`<span class="k">■ done</span> ${esc(ev.result.reason)} — ${ev.result.steps} steps`); loadFindings(); refreshStatus(); }
  });
  sock.onopen = () => sock.send(JSON.stringify({ goal, engagement_id: state.activeEid }));
  sock.onerror = () => add('<span style="color:#e5534b">websocket error</span>');
});

// quick chat
$('#chatSend').addEventListener('click', sendChat);
$('#chatInput').addEventListener('keydown', e => { if (e.key === 'Enter') sendChat(); });
const chatHistory = [];
async function sendChat() {
  const text = $('#chatInput').value.trim(); if (!text) return;
  $('#chatInput').value = '';
  chatHistory.push({ role: 'user', content: text });
  renderChat();
  try {
    const d = await API.post('/chat', { messages: chatHistory });
    chatHistory.push({ role: 'assistant', content: d.content });
  } catch (e) { chatHistory.push({ role: 'assistant', content: 'error: ' + e.message }); }
  renderChat();
}
function renderChat() {
  $('#chatLog').innerHTML = chatHistory.map(m => `<div class="msg ${m.role}">${esc(m.content)}</div>`).join('');
  $('#chatLog').scrollTop = $('#chatLog').scrollHeight;
}

// ---------- skills & tools ----------
async function loadSkills() {
  const d = await API.get('/skills');
  $('#skillsList').innerHTML = d.skills.length ? d.skills.map(s =>
    `<div class="row"><div class="r-top"><b>${esc(s.name)}</b><span class="badge">${s.enabled ? 'enabled' : 'off'}</span></div>
     <div class="muted" style="font-size:.78rem">${esc(s.description || s.slug)}</div></div>`).join('')
    : '<p class="muted">No skills yet. Drop one below.</p>';
}
async function loadTools() {
  const d = await API.get('/tools');
  $('#toolsList').innerHTML = d.tools.map(t =>
    `<div class="row" data-tool="${esc(t.slug)}"><div class="r-top"><b>${esc(t.name)}</b><span class="badge cat">${esc(t.type)}</span></div>
     <div class="muted" style="font-size:.78rem">${esc(t.description || t.slug)}</div></div>`).join('')
    || '<p class="muted">No tools.</p>';
  $$('#toolsList [data-tool]').forEach(r => r.addEventListener('click', () => showUsage(r.dataset.tool)));
}

async function showUsage(slug) {
  let t; try { t = await API.get('/tools/' + slug); } catch (e) { return toast(e.message, 'bad'); }
  $('#usageTitle').textContent = `${t.name} — ${t.binary || slug}`;
  const inst = t.install || {};
  $('#usageBody').innerHTML = `
    <p>${esc(t.description || '')}</p>
    <p class="muted">${esc(t.category || '')} · ${esc(t.license || '')} · <a href="${esc(t.homepage || '#')}" target="_blank">homepage</a>
      ${t.authorized_use_only ? ' · <b>authorized use only</b>' : ''}</p>
    <h3>Install</h3>
    <pre>${Object.entries(inst).map(([k, v]) => k + ': ' + esc(v)).join('\n')}</pre>
    <p class="muted">check: <code>${esc(t.check || '')}</code></p>
    <h3>Usage</h3>
    ${(t.usage || []).map(u => `<div style="margin:.4rem 0"><div>${esc(u.task)}</div>
      <pre>${esc(u.command)}</pre>${u.notes ? `<div class="muted" style="font-size:.78rem">${esc(u.notes)}</div>` : ''}</div>`).join('')}
    ${(t.tips || []).length ? '<h3>Tips</h3><ul>' + t.tips.map(x => `<li class="muted">${esc(x)}</li>`).join('') + '</ul>' : ''}`;
  $('#usageModal').classList.remove('hidden');
}
$('#usageClose').addEventListener('click', () => $('#usageModal').classList.add('hidden'));

let toolkitState = { tools: [] };
async function loadToolkit() {
  let d; try { d = await API.get('/toolkit'); } catch (e) { $('#toolkitGrid').innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  toolkitState = d;
  const wsl = d.wsl || {};
  let plat = `platform: <b>${esc(d.platform)}</b> (install set: ${esc(d.install_key)})`;
  if (wsl.applicable) plat += ` · WSL: ${wsl.available ? 'ready' : '<b style="color:#e65100">not set up</b>'}`;
  plat += d.privileged_enabled ? ' · admin: on' : ' · <b style="color:#e65100">admin off</b> (enable in Settings to install)';
  $('#toolkitPlat').innerHTML = plat;
  $('#toolkitGrid').innerHTML = d.tools.map(t => {
    const st = t.installed === true ? '<span class="badge" style="color:#2ecc71">installed</span>'
      : t.installed === false ? '<span class="badge" style="color:#e5534b">missing</span>'
      : '<span class="badge">unknown</span>';
    return `<label class="row" style="cursor:pointer"><div class="r-top">
      <span><input type="checkbox" data-tk="${esc(t.slug)}"> <b>${esc(t.name)}</b></span>${st}</div>
      <div class="muted" style="font-size:.75rem">${esc(t.category)} · ${esc(t.license)}${t.authorized_use_only ? ' · authorized-use' : ''}</div></label>`;
  }).join('');
}
$('#toolkitRefresh').addEventListener('click', loadToolkit);
$('#toolkitSelectMissing').addEventListener('click', () => {
  $$('#toolkitGrid [data-tk]').forEach((cb, i) => { cb.checked = toolkitState.tools[i]?.installed === false; });
});
$('#toolkitInstall').addEventListener('click', async () => {
  const slugs = $$('#toolkitGrid [data-tk]:checked').map(cb => cb.dataset.tk);
  if (!slugs.length) return toast('select at least one tool', 'bad');
  let prop; try { prop = await API.post('/toolkit/propose', { slugs }); } catch (e) { return toast(e.message, 'bad'); }
  if (!prop.privileged_enabled) return toast('enable administrator mode in Settings first', 'bad');
  if (prop.wsl && prop.wsl.applicable && !prop.wsl.available)
    return toast('WSL is not set up — run install.ps1 first', 'bad');
  const cmds = prop.items.map(i => `• ${i.name}: ${i.command}`).join('\n');
  if (!confirm(`Install ${prop.items.length} tool(s)?\n\nThese commands will run (with sudo where shown):\n\n${cmds}`)) return;
  const box = $('#toolkitStream'); box.classList.remove('hidden'); box.textContent = 'starting…\n';
  const sock = API.ws('/ws/toolkit-install', ev => {
    if (ev.type === 'tool_start') box.textContent += `\n### ${ev.slug}: ${ev.command}\n`;
    else if (ev.type === 'line') box.textContent += ev.line + '\n';
    else if (ev.type === 'tool_done') box.textContent += `>>> ${ev.slug} exit ${ev.exit_status}\n`;
    else if (ev.type === 'tool_error') box.textContent += `!!! ${ev.slug}: ${ev.error}\n`;
    else if (ev.type === 'error') box.textContent += 'ERROR: ' + ev.error + '\n';
    else if (ev.type === 'done') { box.textContent += '\n— finished —\n'; loadToolkit(); }
    box.scrollTop = box.scrollHeight;
  });
  sock.onopen = () => sock.send(JSON.stringify({ token: prop.token }));
});
async function loadPending() {
  const d = await API.get('/install/pending');
  $('#pendingList').innerHTML = d.pending.length ? d.pending.map(p => `
    <div class="p-item">
      <div class="r-top"><b>${esc(p.kind)}</b><span class="badge">${esc(p.source)}${p.trusted_origin === false ? ' · untrusted' : ''}</span></div>
      <div class="muted" style="font-size:.78rem">${esc(p.origin || '')} · ${p.file_count} file(s)</div>
      ${p.issues && p.issues.length ? `<div class="issues">⚠ ${p.issues.map(esc).join('; ')}</div>` : ''}
      <div class="toolbar">
        <button class="btn small" data-approve="${esc(p.token)}" ${p.installable ? '' : 'disabled'}>Approve &amp; install</button>
        <button class="btn small ghost" data-reject="${esc(p.token)}">Reject</button>
      </div>
    </div>`).join('') : '<p class="muted">Nothing pending.</p>';
  $$('#pendingList [data-approve]').forEach(b => b.addEventListener('click', async () => {
    try { const r = await API.post(`/install/${b.dataset.approve}/approve`, {}); toast('installed: ' + (r.installed_as || r.id || r.kind), 'ok'); }
    catch (e) { toast(e.message, 'bad'); }
    loadPending(); loadSkills(); loadTools();
  }));
  $$('#pendingList [data-reject]').forEach(b => b.addEventListener('click', async () => {
    await API.post(`/install/${b.dataset.reject}/reject`, {}); loadPending();
  }));
}

// drag & drop (files AND folders) via the Entries API
function wireDrop(zoneSel) {
  const zone = $(zoneSel);
  ['dragenter', 'dragover'].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.add('drag'); }));
  ['dragleave', 'drop'].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.remove('drag'); }));
  zone.addEventListener('drop', async e => {
    const items = [...(e.dataTransfer.items || [])];
    const pairs = [];
    const walkers = [];
    for (const it of items) {
      const entry = it.webkitGetAsEntry && it.webkitGetAsEntry();
      if (entry) walkers.push(readEntry(entry, '', pairs));
      else if (it.getAsFile) { const f = it.getAsFile(); if (f) pairs.push({ path: f.name, file: f }); }
    }
    await Promise.all(walkers);
    if (!pairs.length) return toast('nothing to upload', 'bad');
    try { await API.uploadFiles(pairs); toast(`staged ${pairs.length} file(s) — review below`, 'ok'); loadPending(); }
    catch (err) { toast(err.message, 'bad'); }
  });
}
function readEntry(entry, prefix, pairs) {
  return new Promise(resolve => {
    if (entry.isFile) entry.file(f => { pairs.push({ path: prefix + entry.name, file: f }); resolve(); });
    else if (entry.isDirectory) {
      const reader = entry.createReader();
      const all = [];
      const readBatch = () => reader.readEntries(async ents => {
        if (!ents.length) { await Promise.all(all); return resolve(); }
        for (const e of ents) all.push(readEntry(e, prefix + entry.name + '/', pairs));
        readBatch();
      });
      readBatch();
    } else resolve();
  });
}

$('#remoteBtn').addEventListener('click', async () => {
  const url = $('#remoteUrl').value.trim(); if (!url) return;
  try { await API.post('/install/remote', { url }); toast('fetched — review below', 'ok'); loadPending(); }
  catch (e) { toast(e.message, 'bad'); }
});

// ---------- settings ----------
async function loadSettingsView() {
  const s = state.settings;
  $('#setBaseUrl').value = s['ollama.base_url'] || '';
  $('#setScope').value = s['scope.policy'] || 'enforce';
  $('#tglInternet').checked = !!s['agent.internet_enabled'];
  $('#tglRemote').checked = !!s['remote.allow_install'];
  $('#tglAdmin').checked = !!s['privileged.enabled'];
  try {
    const models = (await API.get('/ollama/models')).models;
    $('#setModel').innerHTML = models.map(m => `<option ${m === s['ollama.model'] ? 'selected' : ''}>${esc(m)}</option>`).join('');
  } catch { $('#setModel').innerHTML = '<option value="">(Ollama offline)</option>'; }
}
$('#saveSettings').addEventListener('click', async () => {
  const values = {
    'ollama.base_url': $('#setBaseUrl').value.trim(),
    'ollama.model': $('#setModelFree').value.trim() || $('#setModel').value,
    'scope.policy': $('#setScope').value,
    'agent.internet_enabled': $('#tglInternet').checked,
    'remote.allow_install': $('#tglRemote').checked,
    'privileged.enabled': $('#tglAdmin').checked,
  };
  await API.post('/settings', { values });
  $('#settingsSaved').textContent = 'saved ✓';
  setTimeout(() => $('#settingsSaved').textContent = '', 2000);
  await refreshStatus();
});
$('#pullBtn').addEventListener('click', () => {
  const name = $('#pullName').value.trim(); if (!name) return;
  const st = $('#pullStatus'); st.textContent = 'pulling…';
  const sock = API.ws('/ws/pull', ev => {
    if (ev.error) st.textContent = 'error: ' + ev.error;
    else if (ev.status === 'done') { st.textContent = 'done ✓'; loadSettingsView(); }
    else st.textContent = (ev.status || '') + (ev.completed && ev.total ? ` ${Math.round(ev.completed / ev.total * 100)}%` : '');
  });
  sock.onopen = () => sock.send(JSON.stringify({ name }));
});
$$('[data-priv]').forEach(b => b.addEventListener('click', async () => {
  const action = b.dataset.priv;
  const params = action === 'install_system_tool' ? { package: $('#privPkg').value.trim() } : {};
  const box = $('#privResult');
  try {
    const prop = await API.post('/privileged/propose', { action, params });
    if (!prop.privileged_enabled) { box.textContent = 'Enable administrator mode in Capabilities first.'; return; }
    if (!confirm(`Run privileged action?\n\n${prop.description}\n\nCommand:\n${prop.command}`)) { box.textContent = 'cancelled'; return; }
    box.textContent = 'running…';
    const r = await API.post('/privileged/execute', { token: prop.token });
    box.textContent = `exit ${r.exit_status}\n` + r.output;
    refreshStatus();
  } catch (e) { box.textContent = 'error: ' + e.message; }
}));

// ---------- boot ----------
(async function init() {
  wireDrop('#dropSkill'); wireDrop('#dropTool');
  await refreshStatus();
  await refreshEngagements();
  await loadOverview();
})();
