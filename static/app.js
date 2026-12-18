/* JobPilot front end - plain JavaScript, no build step, talks only to the local server. */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const S = { state: null };

async function api(path, opts = {}) {
  const o = { headers: {}, ...opts };
  if (o.body && !(o.body instanceof FormData)) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(o.body); }
  const r = await fetch(path, o);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = j.detail || JSON.stringify(j); } catch (_) {}
    throw new Error(msg);
  }
  const ct = r.headers.get('content-type') || '';
  return ct.includes('json') ? r.json() : r.text();
}
function toast(msg, err = false) {
  const t = document.createElement('div'); t.className = 'toast' + (err ? ' err' : ''); t.textContent = msg;
  document.body.appendChild(t); setTimeout(() => t.remove(), err ? 6000 : 3200);
}
async function busy(btn, fn) {
  const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = '<span class="spin"></span> ' + (btn.dataset.busy || 'Working...');
  try { return await fn(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; btn.innerHTML = old; }
}
const fmtDate = s => s ? new Date(s).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : '';
const ago = s => { if (!s) return 'never'; const m = (Date.now() - new Date(s)) / 60000; return m < 60 ? Math.round(m) + 'm ago' : m < 1440 ? Math.round(m / 60) + 'h ago' : Math.round(m / 1440) + 'd ago'; };
const scoreCls = n => n >= 70 ? 'hi' : n >= 50 ? 'mid' : 'lo';
const STAGE = {
  ready: ['Ready to apply', 'brand'], applying: ['Applying', 'info'], needs_you: ['Needs you', 'warn'], applied: ['Applied', 'info'],
  assessment: ['Assessment', 'violet'], interview: ['Interview', 'ok'], offer: ['Offer 🎉', 'ok'], rejected: ['Rejected', 'bad'],
  failed: ["Couldn't apply", 'bad'], withdrawn: ['Withdrawn', ''],
};
const stageChip = s => `<span class="chip ${STAGE[s]?.[1] || ''}">${STAGE[s]?.[0] || s}</span>`;

/* ------------------------------------------------------------------ shell */
const PAGES = [
  ['dashboard', '📊', 'Dashboard'], ['jobs', '🔎', 'Find jobs'], ['apps', '🗂️', 'Applications'], ['resume', '📄', 'Master resume'],
  ['roles', '🎯', 'Target roles'], ['inbox', '✉️', 'Email updates'], ['companies', '🏢', 'Companies & sources'],
  ['playbook', '🧭', 'Recruiter playbook'], ['settings', '⚙️', 'Settings'],
];
async function boot() {
  S.state = await api('/api/state');
  if (!S.state.onboarded) return wizard(0);
  window.onhashchange = route; route();
}
function shell(active, badge = {}) {
  $('#root').innerHTML = `<div class="app"><aside class="side">
    <div class="logo"><i>🚀</i> JobPilot</div>
    ${PAGES.map(([id, ic, label]) => `<a class="nav ${id === active ? 'on' : ''}" href="#${id}"><span class="ic">${ic}</span>${label}${badge[id] ? `<span class="badge">${badge[id]}</span>` : ''}</a>`).join('')}
    <div class="foot">🔒 100% local. Your data stays on this computer.<br><b>${esc(S.state.profile.first_name || '')}</b></div>
  </aside><main id="main"></main></div>`;
  return $('#main');
}
async function route() {
  const page = (location.hash || '#dashboard').slice(1).split('/')[0];
  S.state = await api('/api/state');
  let badge = {};
  try { const st = await api('/api/stats'); badge = { apps: st.today.needs_you || '', dashboard: '' }; S.stats = st; } catch (_) {}
  const main = shell(page, badge);
  const fn = { dashboard, jobs, apps, resume: resumePage, roles: rolesPage, inbox, companies, playbook, settings }[page] || dashboard;
  try { await fn(main); } catch (e) { main.innerHTML = `<div class="card">Error: ${esc(e.message)}</div>`; }
}

/* ------------------------------------------------------------------ dashboard */
async function dashboard(m) {
  const st = S.stats || await api('/api/stats');
  const ap = S.state.autopilot || {};
  const t = st.today;
  const pct = Math.min(100, Math.round(100 * t.applied / Math.max(1, t.target)));
  m.innerHTML = `
  <div class="row between" style="margin-bottom:16px">
    <div><h1>${greeting()}, ${esc(st.name || 'there')} 👋</h1>
      <div class="sub" style="margin:0">Last job search ${ago(st.last_discovery)} · Email checked ${ago(st.last_email_sync)}</div></div>
    <div class="row">
      <span class="pill ${ap.enabled ? 'on' : 'off'}"><span class="dot"></span>Autopilot ${ap.enabled ? 'ON' : 'OFF'}</span>
      <button class="btn" id="bFind" data-busy="Searching...">🔎 Find jobs now</button>
      <button class="btn primary" id="bQueue" ${t.ready ? '' : 'disabled'}>⚡ Apply to queue (${t.ready})</button>
    </div>
  </div>
  <div class="grid g6">
    <div class="card kpi ok"><div class="lbl">Applied today</div><div class="val">${t.applied}<span class="muted" style="font-size:16px"> / ${t.target}</span></div><div class="bar"><div style="width:${pct}%"></div></div></div>
    <div class="card kpi bad"><div class="lbl">Couldn't apply today</div><div class="val">${t.failed}</div><div class="hint">closed posting, login wall…</div></div>
    <div class="card kpi warn"><div class="lbl">Needs you</div><div class="val">${t.needs_you}</div><div class="hint">review & click Submit</div></div>
    <div class="card kpi brand"><div class="lbl">Ready in queue</div><div class="val">${t.ready}</div><div class="hint">${t.new_jobs} new jobs found today</div></div>
    <div class="card kpi violet"><div class="lbl">Interviews</div><div class="val">${st.totals.interviews}</div><div class="hint">${st.totals.assessments} assessments · ${st.totals.offers} offers</div></div>
    <div class="card kpi"><div class="lbl">Response rate</div><div class="val">${st.totals.response_rate}%</div><div class="hint">${st.totals.applied} applied all-time · 🔥 ${st.totals.streak}-day streak</div></div>
  </div>
  <div class="grid g2" style="margin-top:16px">
    <div class="card"><h2>Last 14 days</h2>${barChart(st.series)}</div>
    <div class="card"><h2>Your funnel</h2>${funnel(st.funnel)}</div>
  </div>
  <div class="grid g3" style="margin-top:16px">
    <div class="card"><h2>⚠️ Needs your attention</h2>${listOr(st.needs_you.concat(st.failed_today.map(x => ({ ...x, failed: 1 }))), x =>
      `<div class="li jobrow" data-app="${x.id}"><div class="grow"><div class="t">${esc(x.company)} — ${esc(x.title)}</div><div class="s">${x.failed ? "❌ Couldn't apply: " : '👉 '}${esc(x.why || '')}</div></div></div>`, 'Nothing waiting on you. 🎉')}</div>
    <div class="card"><h2>⏰ Follow-ups due</h2>${listOr(st.follow_ups, x =>
      `<div class="li jobrow" data-app="${x.id}"><div class="grow"><div class="t">${esc(x.company)}</div><div class="s">${esc(x.title)} · applied ${fmtDate(x.applied_at)}</div></div><span class="chip warn">follow up</span></div>`,
      'No follow-ups due. After 7 days with no reply, send a short note to the recruiter or hiring manager.')}</div>
    <div class="card"><h2>✉️ Latest email updates</h2>${listOr(st.emails, e =>
      `<div class="li"><div class="grow"><div class="t">${esc(e.company || e.sender.replace(/<.*>/, ''))}</div><div class="s">${esc(e.subject)}</div></div>${catChip(e.category)}</div>`,
      S.state.gmail.connected ? 'No recruiting emails yet.' : '<a href="#settings">Connect Gmail</a> to track replies automatically.')}</div>
  </div>
  <div class="grid g2" style="margin-top:16px">
    <div class="card"><h2>🧭 Today's plan (from your recruiter)</h2>${todayPlan(st)}</div>
    <div class="card"><h2>Activity</h2>${listOr(st.activity, a => `<div class="li"><div class="grow s">${esc(a.msg)}</div><span class="muted small">${ago(a.ts)}</span></div>`, 'No activity yet.')}</div>
  </div>`;
  $('#bFind').onclick = e => busy(e.currentTarget, async () => { await api('/api/jobs/discover', { method: 'POST' }); await watchDiscovery(); location.hash = '#jobs'; });
  $('#bQueue').onclick = async () => { await api('/api/apply-queue', { method: 'POST', body: { limit: S.state.autopilot.batch || 5 } }); toast('Opening applications in the browser window. Review each one and click Submit.'); };
  $$('[data-app]', m).forEach(el => el.onclick = () => openApp(+el.dataset.app));
}
const greeting = () => { const h = new Date().getHours(); return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'; };
const listOr = (arr, fn, empty) => arr && arr.length ? `<div class="list">${arr.map(fn).join('')}</div>` : `<div class="empty">${empty}</div>`;
const catChip = c => `<span class="chip ${({ offer: 'ok', interview: 'ok', assessment: 'violet', rejected: 'bad', applied: 'info' })[c] || ''}">${c}</span>`;

function barChart(series) {
  const W = 560, H = 180, max = Math.max(4, ...series.map(s => s.applied + s.failed)), bw = W / series.length;
  const bars = series.map((s, i) => {
    const ha = (s.applied / max) * (H - 30), hf = (s.failed / max) * (H - 30), x = i * bw + bw * 0.18, w = bw * 0.64;
    return `<g><title>${s.day}: ${s.applied} applied, ${s.failed} couldn't apply</title>
      <rect x="${x}" y="${H - 20 - ha}" width="${w}" height="${ha}" rx="3" fill="#6366f1"/>
      <rect x="${x}" y="${H - 20 - ha - hf}" width="${w}" height="${hf}" rx="3" fill="#fca5a5"/>
      <text x="${x + w / 2}" y="${H - 5}" font-size="10" text-anchor="middle" fill="#94a3b8">${s.day.slice(8)}</text>
      ${s.applied ? `<text x="${x + w / 2}" y="${H - 24 - ha - hf}" font-size="10" text-anchor="middle" fill="#475569">${s.applied}</text>` : ''}</g>`;
  }).join('');
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Applications per day">${bars}</svg>
    <div class="row small muted"><span><b style="color:#6366f1">■</b> applied</span><span><b style="color:#fca5a5">■</b> couldn't apply</span></div>`;
}
function funnel(f) {
  const max = Math.max(1, ...f.map(x => x.n));
  return f.map((x, i) => `<div style="margin-bottom:9px"><div class="row between small"><b>${x.label}</b><span>${x.n}${i > 1 && f[i - 1].n ? ` <span class="muted">(${Math.round(100 * x.n / f[i - 1].n)}%)</span>` : ''}</span></div>
    <div class="bar" style="height:9px"><div style="width:${Math.max(2, 100 * x.n / max)}%"></div></div></div>`).join('');
}
function todayPlan(st) {
  const t = st.today, items = [];
  if (t.needs_you) items.push(`Finish the <b>${t.needs_you}</b> application(s) waiting for you — they're already filled in.`);
  if (t.applied < t.target) items.push(`Apply to <b>${t.target - t.applied}</b> more strong-match roles (score 60+). Quality beats volume.`);
  if (st.follow_ups.length) items.push(`Send <b>${st.follow_ups.length}</b> follow-up note(s) — short, polite, restate one strength.`);
  items.push('Send 3–5 networking messages (alumni, ex-colleagues, hiring managers) — referrals get 5–10× more interviews.');
  if (st.situation === 'intl_masters') items.push('Apply to strong-fit roles even if they say "no sponsorship" — exceptions happen for good candidates. Get a referral for those; check the employer is E-Verify (required for STEM OPT).');
  if (st.situation === 'laid_off') items.push('Block 30 min for one high-value conversation (former manager, recruiter you know).');
  return `<ol class="playbook">${items.map(i => `<li>${i}</li>`).join('')}</ol>`;
}
async function watchDiscovery(el) {
  for (;;) {
    const p = await api('/api/jobs/progress');
    if (el) el.innerHTML = p.running ? `<span class="spin"></span> ${esc(p.step)} — ${p.found} matches, ${p.new} new` : '';
    if (!p.running) { toast(`Search finished: ${p.new} new matching jobs.` + (p.errors.length ? ' ' + p.errors[0] : '')); return p; }
    await new Promise(r => setTimeout(r, 1500));
  }
}

/* ------------------------------------------------------------------ jobs */
async function jobs(m) {
  const f = S.jobFilter || (S.jobFilter = { status: 'new', q: '', min: 0, sponsor: false });
  const data = await api(`/api/jobs?status=${f.status}&q=${encodeURIComponent(f.q)}&min_score=${f.min}&sponsor_ok=${f.sponsor}`);
  const c = data.counts;
  m.innerHTML = `
  <div class="row between"><div><h1>Find jobs</h1><p class="sub">Matched against your target roles from company career sites and job boards. Ranked by fit score.</p></div>
    <div class="row"><button class="btn" id="bAdd">➕ Add a job (link or paste)</button><button class="btn primary" id="bFind">🔎 Find jobs now</button></div></div>
  <div id="prog" class="small" style="margin-bottom:8px"></div>
  <div class="card">
    <div class="tabs">${[['new', 'New'], ['saved', 'Saved'], ['queued', 'Queued'], ['dismissed', 'Dismissed'], ['all', 'All']].map(([k, l]) =>
      `<div class="tab ${f.status === k ? 'on' : ''}" data-st="${k}">${l} ${k === 'all' ? '' : `<span class="muted">${c[k] || 0}</span>`}</div>`).join('')}</div>
    <div class="row" style="margin-bottom:10px">
      <input id="q" placeholder="Search title, company, location" value="${esc(f.q)}" style="max-width:320px">
      <label class="row small">Min score <input id="min" type="range" min="0" max="90" step="5" value="${f.min}" style="width:140px"> <b id="minv">${f.min}</b></label>
      <label class="check small" title="Off by default: strong candidates often get sponsored even when a posting says otherwise"><input type="checkbox" id="sp" ${f.sponsor ? 'checked' : ''}> Hide jobs that mention sponsorship limits</label>
      <span class="grow"></span>
      ${f.status === 'new' ? `<button class="btn sm" id="bTop">⚡ Queue top 10 (score ≥ 60)</button>` : ''}
    </div>
    ${data.jobs.length ? `<div class="list">${data.jobs.map(jobRow).join('')}</div>` :
      `<div class="empty">No jobs here yet. ${S.state.has_roles ? 'Click <b>Find jobs now</b>.' : 'Pick your <a href="#roles">target roles</a> first.'}</div>`}
  </div>`;
  $$('.tab', m).forEach(t => t.onclick = () => { f.status = t.dataset.st; route(); });
  $('#q').onkeydown = e => { if (e.key === 'Enter') { f.q = e.target.value; route(); } };
  $('#min').oninput = e => $('#minv').textContent = e.target.value;
  $('#min').onchange = e => { f.min = +e.target.value; route(); };
  $('#sp').onchange = e => { f.sponsor = e.target.checked; route(); };
  $('#bFind').onclick = async () => { await api('/api/jobs/discover', { method: 'POST' }); await watchDiscovery($('#prog')); route(); };
  $('#bAdd').onclick = addJobModal;
  if ($('#bTop')) $('#bTop').onclick = e => busy(e.currentTarget, async () => {
    const top = data.jobs.filter(j => j.score >= 60).slice(0, 10);
    for (const j of top) { e.currentTarget.innerHTML = `<span class="spin"></span> Tailoring ${esc(j.company)}...`; await api(`/api/jobs/${j.id}/queue`, { method: 'POST', body: {} }); }
    toast(`${top.length} jobs queued with tailored resumes.`); route();
  });
  $$('.jobrow', m).forEach(r => r.onclick = ev => { if (!ev.target.closest('button')) openJob(+r.dataset.id); });
  $$('[data-act]', m).forEach(b => b.onclick = ev => busy(b, async () => {
    const id = +b.dataset.id, act = b.dataset.act;
    if (act === 'queue') { const r = await api(`/api/jobs/${id}/queue`, { method: 'POST', body: {} }); toast(r.warning || 'Tailored resume + cover letter ready. Find it in Applications.'); }
    else await api(`/api/jobs/${id}/status`, { method: 'POST', body: { status: act } });
    route();
  }));
  if (S.discoveryRunning) { S.discoveryRunning = false; watchDiscovery($('#prog')).then(route); }
}
function jobRow(j) {
  const d = j.score_detail || {};
  return `<div class="li jobrow" data-id="${j.id}">
    <div class="score ${scoreCls(j.score)}">${j.score}</div>
    <div class="grow"><div class="t">${esc(j.title)}</div>
      <div class="s">${esc(j.company)} · ${esc(j.location || 'Location n/a')}${j.salary ? ' · ' + esc(j.salary) : ''} · <span class="muted">${esc(j.source)} · found ${ago(j.found_at)}</span></div>
      <div class="row" style="gap:5px;margin-top:4px">
        ${j.sponsorship === 'no' ? '<span class="chip warn" title="Employer policy - recruiters often make exceptions for a strong fit">Says no sponsorship · apply if strong fit</span>' : j.sponsorship === 'citizen' ? '<span class="chip bad" title="Security clearance / export control - usually a legal requirement">Citizenship/clearance required</span>' : j.sponsorship === 'yes' ? '<span class="chip ok">Sponsors visas</span>' : ''}
        ${d.years_required ? `<span class="chip">${d.years_required}+ yrs</span>` : ''}
        ${j.matched_role ? `<span class="chip brand">${esc(j.matched_role)}</span>` : ''}
        ${(d.matched || []).slice(0, 5).map(k => `<span class="chip ok">✓ ${esc(k)}</span>`).join('')}
      </div></div>
    <div class="row" style="gap:6px">
      ${j.status !== 'queued' ? `<button class="btn sm primary" data-act="queue" data-id="${j.id}" data-busy="Tailoring...">Tailor & queue</button>` : '<span class="chip brand">Queued</span>'}
      ${j.status === 'new' ? `<button class="btn sm" data-act="saved" data-id="${j.id}">Save</button>` : ''}
      ${j.status !== 'dismissed' && j.status !== 'queued' ? `<button class="btn sm ghost" data-act="dismissed" data-id="${j.id}" title="Not interested">✕</button>` : ''}
    </div></div>`;
}
async function openJob(id) {
  const j = await api(`/api/jobs/${id}`), d = j.score_detail || {};
  drawer(`<div class="row between"><div><h1>${esc(j.title)}</h1><div class="sub">${esc(j.company)} · ${esc(j.location)} ${j.salary ? '· ' + esc(j.salary) : ''}</div></div>
    <div class="row"><button class="btn" id="jOpen">Open posting ↗</button>
    ${j.app ? `<button class="btn primary" id="jApp">View application</button>` : `<button class="btn primary" id="jQ" data-busy="Tailoring...">Tailor resume & queue</button>`}</div></div>
    <div class="grid g2"><div class="card"><h2>Fit score: ${j.score}/100</h2>
      ${[['Title match', d.title], ['Skills match', d.skills], ['Seniority fit', d.level], ['Location fit', d.location]].map(([l, v]) =>
        `<div style="margin-bottom:8px"><div class="row between small"><b>${l}</b><span>${Math.round((v || 0) * 100)}%</span></div><div class="bar"><div style="width:${(v || 0) * 100}%"></div></div></div>`).join('')}
      ${j.sponsorship === 'no' ? '<div class="callout warn"><b>The posting says it won\'t sponsor.</b> That\'s a policy, not a law — when the fit is strong, hiring managers often make an exception. Apply, and answer the sponsorship question honestly. A referral helps most here.</div>' : ''}
      ${j.sponsorship === 'citizen' ? '<div class="callout warn"><b>Citizenship or security clearance required.</b> For clearance / export-control (ITAR) roles this is usually a legal requirement the employer can\'t waive. Apply only if you meet it.</div>' : ''}
    </div><div class="card"><h2>Skills</h2><div class="small muted">You have</div><div class="kw">${(d.matched || []).map(k => `<span class="chip ok">${esc(k)}</span>`).join('') || '—'}</div>
      <div class="small muted" style="margin-top:10px">They ask for (not on your resume)</div><div class="kw">${(d.missing || []).map(k => `<span class="chip warn">${esc(k)}</span>`).join('') || '—'}</div>
      <p class="small muted">Add a missing skill to your master resume only if you genuinely have it.</p></div></div>
    <h2 style="margin-top:16px">Job description</h2><div class="jd">${esc(j.description || 'No description captured.')}</div>`);
  $('#jOpen').onclick = () => window.open(j.url, '_blank');
  if ($('#jApp')) $('#jApp').onclick = () => openApp(j.app.id);
  if ($('#jQ')) $('#jQ').onclick = e => busy(e.currentTarget, async () => { const r = await api(`/api/jobs/${id}/queue`, { method: 'POST', body: {} }); closeDrawer(); openApp(r.app_id); });
}
function addJobModal() {
  modal(`<h2>Add a job</h2><p class="sub">Paste a job link (company career page, LinkedIn, Indeed…). If the page needs a login, paste the description too.</p>
    <label class="f">Job link<input id="mUrl" placeholder="https://..."></label>
    <div class="form-grid" style="grid-template-columns:1fr 1fr 1fr"><label class="f">Title (optional)<input id="mT"></label><label class="f">Company (optional)<input id="mC"></label><label class="f">Location<input id="mL"></label></div>
    <label class="f">Job description (optional)<textarea id="mD" rows="7"></textarea></label>
    <div class="callout small">💡 Faster: use the <b>Save to JobPilot</b> browser button (Settings → Browser button) while you browse LinkedIn or Indeed.</div>
    <div class="row" style="justify-content:flex-end;margin-top:14px"><button class="btn" onclick="closeModal()">Cancel</button><button class="btn primary" id="mGo" data-busy="Reading job...">Add job</button></div>`);
  $('#mGo').onclick = e => busy(e.currentTarget, async () => {
    const r = await api('/api/jobs/import', { method: 'POST', body: { url: $('#mUrl').value, title: $('#mT').value, company: $('#mC').value, location: $('#mL').value, text: $('#mD').value } });
    closeModal(); toast(r.existing ? 'Already in your list.' : 'Job added to Saved.'); openJob(r.job_id);
  });
}

/* ------------------------------------------------------------------ applications */
const COLS = ['ready', 'needs_you', 'applied', 'assessment', 'interview', 'offer', 'rejected', 'failed'];
async function apps(m) {
  const rows = await api('/api/apps');
  m.innerHTML = `<div class="row between"><div><h1>Applications</h1><p class="sub">Every application from tailored → applied → interview → offer. Click a card for documents, timeline and actions.</p></div>
    <div class="row"><a class="btn" href="/api/export">⬇️ Export all (CSV + files)</a><button class="btn primary" id="bQ">⚡ Apply to queue</button></div></div>
    <div class="kanban">${COLS.map(c => {
      const items = rows.filter(r => r.stage === c || (c === 'ready' && r.stage === 'applying') || (c === 'rejected' && r.stage === 'withdrawn'));
      return `<div class="col"><h3><span>${STAGE[c][0]}</span><span class="muted">${items.length}</span></h3>${items.map(r => `<div class="kcard" data-app="${r.id}">
        <div class="t">${esc(r.company)}</div><div class="s">${esc(r.title)}</div>
        <div class="row" style="gap:5px;margin-top:6px">${r.coverage != null ? `<span class="chip ${r.coverage >= 60 ? 'ok' : 'warn'}">ATS ${r.coverage}%</span>` : ''}
        ${r.stage === 'applying' ? '<span class="chip info"><span class="spin"></span> applying</span>' : ''}
        <span class="muted small">${r.applied_at ? 'applied ' + fmtDate(r.applied_at) : 'added ' + fmtDate(r.created_at)}</span></div>
        ${r.failed_reason && ['failed', 'needs_you'].includes(r.stage) ? `<div class="s" style="margin-top:4px;color:#b45309">${esc(r.failed_reason).slice(0, 90)}</div>` : ''}
      </div>`).join('') || '<div class="muted small" style="padding:6px">—</div>'}</div>`;
    }).join('')}</div>`;
  $$('[data-app]', m).forEach(el => el.onclick = () => openApp(+el.dataset.app));
  $('#bQ').onclick = async () => { await api('/api/apply-queue', { method: 'POST', body: { limit: S.state.autopilot.batch || 5 } }); toast('Opening the next applications in the JobPilot browser window...'); setTimeout(route, 4000); };
}
async function openApp(id, tab = 'resume') {
  const a = await api(`/api/apps/${id}`), j = a.job, kw = a.keywords || {};
  const stageOpts = Object.keys(STAGE).filter(s => s !== 'applying').map(s => `<option value="${s}" ${s === a.stage ? 'selected' : ''}>${STAGE[s][0]}</option>`).join('');
  drawer(`<div class="row between" style="align-items:flex-start"><div><h1>${esc(j.title)}</h1><div class="sub">${esc(j.company)} · ${esc(j.location)} · ${stageChip(a.stage)}</div></div>
      <div class="row"><select id="aStage" style="width:auto">${stageOpts}</select><button class="btn ghost danger sm" id="aDel">Remove</button></div></div>
    ${a.failed_reason && ['failed', 'needs_you'].includes(a.stage) ? `<div class="callout warn" style="margin-bottom:12px">${esc(a.failed_reason)}</div>` : ''}
    <div class="card tight row" style="margin-bottom:14px">
      <button class="btn primary" id="aApply" data-busy="Filling the application...">🤖 Auto-fill application</button>
      <button class="btn ok" id="aDone">✅ I applied</button>
      <button class="btn" id="aFail">❌ Couldn't apply</button>
      <button class="btn" id="aOpen">Open posting ↗</button>
      <span class="grow"></span>
      ${a.resume_pdf ? `<a class="btn sm" href="/api/apps/${id}/file/pdf" target="_blank">Resume PDF</a><a class="btn sm" href="/api/apps/${id}/file/docx">Resume Word</a><a class="btn sm" href="/api/apps/${id}/file/cover" target="_blank">Cover letter</a>` : ''}
    </div>
    <div class="tabs">${[['resume', 'Tailored resume'], ['cover', 'Cover letter'], ['edit', 'Edit resume'], ['timeline', 'Timeline'], ['notes', 'Notes & contacts'], ['jd', 'Job description']].map(([k, l]) => `<div class="tab ${tab === k ? 'on' : ''}" data-tab="${k}">${l}</div>`).join('')}</div>
    <div id="aBody"></div>`);
  const body = $('#aBody');
  const tabs = {
    resume: () => body.innerHTML = a.resume_json ? `<div class="grid" style="grid-template-columns:2fr 1fr">
        <iframe class="preview" src="/api/apps/${id}/preview?t=${Date.now()}"></iframe>
        <div><div class="card"><h2>ATS keyword match: ${kw.coverage ?? '—'}%</h2>
          <div class="small muted">In your resume</div><div class="kw">${(kw.matched || []).map(k => `<span class="chip ok">${esc(k)}</span>`).join('') || '—'}</div>
          <div class="small muted" style="margin-top:10px">Missing from your resume</div><div class="kw">${(kw.missing || []).map(k => `<span class="chip warn">${esc(k)}</span>`).join('') || '—'}</div>
          <p class="small muted">Tailored with ${kw.mode === 'ai' ? 'AI' : 'built-in rules'}. Only add a missing keyword if it's true for you.</p>
          <button class="btn sm" id="aRe" data-busy="Re-tailoring...">↻ Re-tailor</button></div></div></div>` :
        `<div class="empty"><button class="btn primary" id="aRe" data-busy="Tailoring...">Tailor resume & cover letter</button></div>`,
    cover: () => body.innerHTML = `<textarea id="aCL" style="min-height:420px">${esc(a.cover_letter || '')}</textarea><div class="row" style="margin-top:8px"><button class="btn primary" id="aCLs" data-busy="Saving...">Save & regenerate PDF</button></div>`,
    edit: () => body.innerHTML = `<p class="small muted">Edit this job's tailored resume. (To change all future resumes, edit your <a href="#resume">master resume</a>.)</p><div id="ed"></div><button class="btn primary" id="aEdS" data-busy="Saving...">Save & regenerate PDF/Word</button>`,
    timeline: () => body.innerHTML = `<div class="card">${listOr(a.events, e => `<div class="li"><span class="chip ${e.kind === 'ai_answer' ? 'ok' : ''}">${e.kind === 'ai_answer' ? '🤖 AI answered' : esc(e.kind.replace(/_/g, ' '))}</span><div class="grow s">${esc(e.detail)}</div><span class="muted small">${new Date(e.ts).toLocaleString()}</span></div>`, 'No events')}</div>
      <div class="card" style="margin-top:12px"><h2>Emails</h2>${listOr(a.emails, e => `<div class="li">${catChip(e.category)}<div class="grow"><div class="t">${esc(e.subject)}</div><div class="s">${esc(e.sender)} · ${new Date(e.ts).toLocaleString()}</div><div class="s">${esc(e.snippet).slice(0, 220)}</div></div></div>`, 'No emails linked yet.')}</div>`,
    notes: () => body.innerHTML = `<label class="f">Recruiter / hiring manager / referral contact<input id="aCt" value="${esc(a.contact || '')}" placeholder="Name, email, LinkedIn"></label>
      <label class="f">Notes<textarea id="aNt" style="min-height:220px" placeholder="Interview dates, questions asked, salary range discussed...">${esc(a.notes || '')}</textarea></label>
      <div class="row"><button class="btn primary" id="aNs">Save notes</button><button class="btn" id="aFu">I followed up (remind me in 7 days)</button></div>`,
    jd: () => body.innerHTML = `<div class="jd">${esc(j.description || '')}</div>`,
  };
  const show = k => {
    $$('.tab', $('.drawer')).forEach(t => t.classList.toggle('on', t.dataset.tab === k)); tabs[k]();
    if ($('#aRe')) $('#aRe').onclick = e => busy(e.currentTarget, async () => { await api(`/api/apps/${id}/prepare`, { method: 'POST' }); openApp(id); });
    if ($('#aCLs')) $('#aCLs').onclick = e => busy(e.currentTarget, async () => { await api(`/api/apps/${id}/save`, { method: 'POST', body: { cover_letter: $('#aCL').value } }); toast('Cover letter saved.'); });
    if (k === 'edit') { const ed = resumeEditor($('#ed'), a.resume_json || {}); $('#aEdS').onclick = e => busy(e.currentTarget, async () => { await api(`/api/apps/${id}/save`, { method: 'POST', body: { resume_json: ed() } }); toast('Saved.'); openApp(id); }); }
    if ($('#aNs')) $('#aNs').onclick = async () => { await api(`/api/apps/${id}/save`, { method: 'POST', body: { notes: $('#aNt').value, contact: $('#aCt').value } }); toast('Saved.'); };
    if ($('#aFu')) $('#aFu').onclick = async () => { await api(`/api/apps/${id}/followup`, { method: 'POST', body: { days: 7 } }); toast('Logged. Reminder in 7 days.'); };
  };
  $$('.tab', $('.drawer')).forEach(t => t.onclick = () => show(t.dataset.tab));
  show(tab);
  $('#aStage').onchange = async e => { await api(`/api/apps/${id}/stage`, { method: 'POST', body: { stage: e.target.value } }); toast('Stage updated.'); openApp(id, tab); };
  $('#aDone').onclick = async () => { await api(`/api/apps/${id}/stage`, { method: 'POST', body: { stage: 'applied', note: 'Marked applied by you' } }); toast('Nice! Logged as applied. Follow-up reminder set for 7 days.'); openApp(id, tab); };
  $('#aFail').onclick = async () => { const why = prompt("What stopped you? (e.g. posting closed, required account, not eligible)"); if (why === null) return; await api(`/api/apps/${id}/stage`, { method: 'POST', body: { stage: 'failed', note: why || "Couldn't apply" } }); openApp(id, tab); };
  $('#aOpen').onclick = () => api('/api/open', { method: 'POST', body: { url: j.url } });
  $('#aDel').onclick = async () => { if (confirm('Remove this application and its files?')) { await api(`/api/apps/${id}`, { method: 'DELETE' }); closeDrawer(); route(); } };
  $('#aApply').onclick = e => busy(e.currentTarget, async () => {
    const r = await api(`/api/apps/${id}/apply`, { method: 'POST' });
    if (r.submitted) toast('Submitted! ✅');
    else if (r.needs_you) toast('Filled what I could — switch to the JobPilot browser window, check the form and click Submit. I\'ll detect it automatically.');
    else toast(r.reason || 'Could not apply', true);
    openApp(id, tab);
  });
}
function drawer(html) {
  closeDrawer();
  const o = document.createElement('div'); o.className = 'overlay'; o.id = 'ov';
  o.innerHTML = `<div class="drawer"><div style="text-align:right"><button class="btn ghost" onclick="closeDrawer()">✕ Close</button></div>${html}</div>`;
  o.onclick = e => { if (e.target === o) closeDrawer(); };
  document.body.appendChild(o);
}
function closeDrawer() { const o = $('#ov'); if (o) { o.remove(); if (['#apps', '#jobs', '#dashboard', ''].includes(location.hash)) route(); } }
function modal(html) { closeModal(); const o = document.createElement('div'); o.className = 'modal-wrap'; o.id = 'mw'; o.innerHTML = `<div class="modal">${html}</div>`; document.body.appendChild(o); }
function closeModal() { const o = $('#mw'); if (o) o.remove(); }

/* ------------------------------------------------------------------ resume editor (shared) */
function resumeEditor(el, r) {
  r = JSON.parse(JSON.stringify(r || {}));
  r.basics = r.basics || {}; ['skills', 'experience', 'education', 'projects', 'certifications', 'extras'].forEach(k => r[k] = r[k] || []);
  const inp = (path, val, ph = '') => `<input data-p="${path}" value="${esc(val || '')}" placeholder="${ph}">`;
  const lines = (path, arr, rows = 4) => `<textarea data-p="${path}" data-lines="1" rows="${rows}" placeholder="One per line">${esc((arr || []).join('\n'))}</textarea>`;
  const section = (title, key, fields, bulletKey, blank) => `<h3 style="margin-top:16px">${title} <button class="btn sm" data-add="${key}">+ Add</button></h3>
    ${r[key].map((x, i) => `<div class="edit-item"><div class="form-grid">${fields.map(([f, l]) => `<label class="f">${l}${inp(`${key}.${i}.${f}`, x[f])}</label>`).join('')}</div>
      <label class="f">${bulletKey === 'details' ? 'Details / coursework / honors' : 'Bullets'} (one per line)${lines(`${key}.${i}.${bulletKey}`, x[bulletKey], 5)}</label>
      <div class="row"><button class="btn sm" data-up="${key}.${i}">↑</button><button class="btn sm danger" data-del="${key}.${i}">Delete</button></div></div>`).join('')}`;
  const draw = () => {
    el.innerHTML = `<div class="form-grid">${[['name', 'Full name'], ['headline', 'Headline'], ['email', 'Email'], ['phone', 'Phone'], ['location', 'City, ST'], ['linkedin', 'LinkedIn'], ['github', 'GitHub'], ['website', 'Website']]
      .map(([f, l]) => `<label class="f">${l}${inp('basics.' + f, r.basics[f])}</label>`).join('')}</div>
      <label class="f">Summary<textarea data-p="summary" rows="3">${esc(r.summary || '')}</textarea></label>
      <h3>Skills <button class="btn sm" data-add="skills">+ Add group</button></h3>
      ${r.skills.map((g, i) => `<div class="row" style="margin-bottom:6px;flex-wrap:nowrap"><input data-p="skills.${i}.group" value="${esc(g.group)}" style="max-width:180px"><input data-p="skills.${i}.items" data-csv="1" value="${esc((g.items || []).join(', '))}"><button class="btn sm danger" data-del="skills.${i}">✕</button></div>`).join('')}
      ${section('Experience', 'experience', [['title', 'Title'], ['company', 'Company'], ['location', 'Location'], ['start', 'Start'], ['end', 'End']], 'bullets')}
      ${section('Projects', 'projects', [['name', 'Name'], ['tech', 'Tech used'], ['link', 'Link']], 'bullets')}
      ${section('Education', 'education', [['school', 'School'], ['degree', 'Degree'], ['field', 'Field'], ['location', 'Location'], ['start', 'Start'], ['end', 'End / expected'], ['gpa', 'GPA']], 'details')}
      <label class="f" style="margin-top:14px">Certifications (one per line)${lines('certifications', r.certifications, 3)}</label>`;
    $$('[data-add]', el).forEach(b => b.onclick = () => { collect(); const k = b.dataset.add;
      const blank = { skills: { group: 'New group', items: [] }, experience: { title: '', company: '', location: '', start: '', end: '', bullets: [] }, projects: { name: '', tech: '', link: '', bullets: [] }, education: { school: '', degree: '', field: '', details: [] } }[k];
      r[k].unshift(blank); draw(); });
    $$('[data-del]', el).forEach(b => b.onclick = () => { collect(); const [k, i] = b.dataset.del.split('.'); r[k].splice(+i, 1); draw(); });
    $$('[data-up]', el).forEach(b => b.onclick = () => { collect(); const [k, i] = b.dataset.up.split('.'); if (+i > 0) { const t = r[k][i]; r[k][i] = r[k][i - 1]; r[k][i - 1] = t; } draw(); });
  };
  const collect = () => {
    $$('[data-p]', el).forEach(f => {
      const parts = f.dataset.p.split('.'); let o = r;
      for (let i = 0; i < parts.length - 1; i++) o = o[parts[i]];
      let v = f.value;
      if (f.dataset.lines) v = v.split('\n').map(s => s.trim()).filter(Boolean);
      if (f.dataset.csv) v = v.split(',').map(s => s.trim()).filter(Boolean);
      o[parts[parts.length - 1]] = v;
    });
    return r;
  };
  draw();
  return collect;
}

/* ------------------------------------------------------------------ master resume page */
async function resumePage(m) {
  const master = await api('/api/master'), sc = await api('/api/master/score'), tpl = S.state.profile.template || 'modern';
  m.innerHTML = `<div class="row between"><div><h1>Master resume</h1><p class="sub">Your complete resume. Every job gets a tailored copy made from this.</p></div>
    <div class="row"><select id="tpl" style="width:auto">${Object.entries(S.state.templates).map(([k, l]) => `<option value="${k}" ${k === tpl ? 'selected' : ''}>${l}</option>`).join('')}</select>
    <a class="btn" href="/api/master/download/pdf" target="_blank">PDF</a><a class="btn" href="/api/master/download/docx">Word</a>
    <label class="btn">⬆️ Upload new CV<input type="file" id="up" accept=".pdf,.docx,.txt" hidden></label>
    <button class="btn" id="rb" data-busy="Rebuilding...">↻ Rebuild from CV</button></div></div>
    <div class="grid" style="grid-template-columns:1.1fr 1fr">
      <div class="card"><div class="row between"><h2>Edit</h2><button class="btn primary" id="sv" data-busy="Saving...">Save changes</button></div><div id="ed"></div></div>
      <div><div class="card" style="margin-bottom:14px"><h2>Recruiter check: ${sc.score}/100</h2>${sc.checks.map(c => `<div class="small">${c.ok ? '✅' : '⚠️'} ${esc(c.label)}</div>`).join('')}
        <p class="small muted">${sc.quantified}/${sc.bullets} bullets have numbers. Recruiters skim for impact: “Cut report time 40% by automating X with Python.”</p></div>
        <iframe class="preview" id="pv" src="/api/master/preview?template=${tpl}"></iframe></div></div>`;
  const get = resumeEditor($('#ed'), master);
  $('#sv').onclick = e => busy(e.currentTarget, async () => { await api('/api/master', { method: 'POST', body: get() }); toast('Saved. New tailored resumes will use this.'); route(); });
  $('#tpl').onchange = async e => { await api('/api/profile', { method: 'POST', body: { template: e.target.value } }); $('#pv').src = '/api/master/preview?template=' + e.target.value; };
  $('#rb').onclick = e => { if (confirm('Rebuild the master resume from your uploaded CV? Your edits here will be replaced.')) busy(e.currentTarget, async () => { await api('/api/master/build', { method: 'POST' }); route(); }); };
  $('#up').onchange = async e => { const fd = new FormData(); fd.append('file', e.target.files[0]); try { await api('/api/resume/upload', { method: 'POST', body: fd }); toast('CV uploaded. Click "Rebuild from CV" to regenerate the master.'); } catch (x) { toast(x.message, true); } };
}

/* ------------------------------------------------------------------ roles */
async function rolesPage(m) {
  let roles = await api('/api/roles');
  const draw = () => {
    const n = roles.filter(r => r.selected).length;
    m.innerHTML = `<div class="row between"><div><h1>Target roles</h1><p class="sub">The 30 roles your background fits best. Tick the ones to search for (5–10 works best).</p></div>
      <div class="row"><button class="btn" id="add">+ Add my own</button><button class="btn" id="re" data-busy="Thinking like a recruiter...">↻ Re-suggest</button><button class="btn primary" id="sv">Save ${n} selected</button></div></div>
      ${['core', 'adjacent', 'stretch'].map(tier => { const list = roles.map((r, i) => ({ ...r, i })).filter(r => (r.tier || 'core') === tier); return list.length ? `
      <h2 style="margin-top:8px">${{ core: '🎯 Core fit', adjacent: '↔️ Adjacent', stretch: '🚀 Stretch' }[tier]}</h2>
      <div class="grid g3" style="margin-bottom:18px">${list.map(r => `<label class="card tight" style="cursor:pointer;${r.selected ? 'border-color:#818cf8;background:#fafaff' : ''}">
        <div class="row between" style="flex-wrap:nowrap"><div class="check"><input type="checkbox" data-i="${r.i}" ${r.selected ? 'checked' : ''}><b>${esc(r.title)}</b></div><span class="chip ${r.fit >= 75 ? 'ok' : r.fit >= 55 ? 'warn' : ''}">${r.fit}%</span></div>
        <div class="small muted">${esc(r.category || '')} · ${esc(r.level || '')}</div>
        <div class="small" style="margin:6px 0">${esc(r.why || '')}</div>
        <div class="kw">${(r.keywords || []).slice(0, 8).map(k => `<span class="chip">${esc(k)}</span>`).join('')}</div>
        ${r.gaps ? `<div class="small muted" style="margin-top:6px">To strengthen: ${esc(r.gaps)}</div>` : ''}</label>`).join('')}</div>` : ''; }).join('') || '<div class="empty">No suggestions yet. Click Re-suggest.</div>'}`;
    $$('input[data-i]', m).forEach(c => c.onchange = () => { roles[+c.dataset.i].selected = c.checked; draw(); });
    $('#sv').onclick = async () => { await api('/api/roles', { method: 'POST', body: roles }); toast('Saved. Jobs will be re-scored for these roles.'); };
    $('#re').onclick = e => busy(e.currentTarget, async () => { roles = (await api('/api/roles/suggest', { method: 'POST' })).roles; draw(); });
    $('#add').onclick = () => { const t = prompt('Job title to target (e.g. "Revenue Operations Analyst")'); if (t) { roles.unshift({ title: t, category: 'Custom', fit: 70, tier: 'core', why: 'Added by you', selected: true, search_terms: [t], keywords: [] }); draw(); } };
  };
  draw();
}

/* ------------------------------------------------------------------ inbox */
async function inbox(m) {
  const emails = await api('/api/emails'), appsList = await api('/api/apps'), g = S.state.gmail;
  m.innerHTML = `<div class="row between"><div><h1>Email updates</h1><p class="sub">Recruiting emails from Gmail, sorted into confirmations, assessments, interviews, offers and rejections. Linked applications move forward automatically.</p></div>
    <div class="row">${g.connected ? `<span class="pill on"><span class="dot"></span>${esc(g.address)}</span><button class="btn primary" id="sy" data-busy="Reading Gmail...">↻ Check email now</button>` : '<a class="btn primary" href="#settings">Connect Gmail</a>'}</div></div>
    <div class="card">${emails.length ? `<table><tr><th>Type</th><th>From / subject</th><th>Application</th><th>Date</th></tr>${emails.map(e => `<tr><td>${catChip(e.category)}</td>
      <td><b>${esc(e.subject)}</b><div class="small muted">${esc(e.sender)}</div><div class="small">${esc((e.snippet || '').slice(0, 180))}</div></td>
      <td><select data-e="${e.id}" style="min-width:200px"><option value="">— not linked —</option>${appsList.map(a => `<option value="${a.id}" ${a.id === e.app_id ? 'selected' : ''}>${esc(a.company)} – ${esc(a.title).slice(0, 40)}</option>`).join('')}</select></td>
      <td class="small">${new Date(e.ts).toLocaleDateString()}</td></tr>`).join('')}</table>` : '<div class="empty">No recruiting emails found yet.</div>'}</div>`;
  if ($('#sy')) $('#sy').onclick = e => busy(e.currentTarget, async () => { const r = await api('/api/gmail/sync', { method: 'POST', body: {} }); r.ok ? toast(`Checked ${r.scanned} emails · ${r.matched} linked · ${r.updated} updates`) : toast(r.error, true); route(); });
  $$('select[data-e]', m).forEach(s => s.onchange = async () => { await api(`/api/emails/${s.dataset.e}/link`, { method: 'POST', body: { app_id: s.value ? +s.value : null } }); toast('Linked.'); });
}

/* ------------------------------------------------------------------ companies & sources */
async function companies(m) {
  const list = await api('/api/companies'), st = S.state, be = st.boards_enabled, sk = st.source_keys;
  m.innerHTML = `<h1>Companies & sources</h1><p class="sub">Where JobPilot looks for jobs. Company career sites are checked directly (the most reliable source - apply there, not via aggregators).</p>
  <div class="grid g2"><div class="card"><h2>Job boards</h2>
    ${[['remotive', 'Remotive (remote jobs)', ''], ['jobicy', 'Jobicy (remote US jobs)', ''], ['adzuna', 'Adzuna (millions of US listings incl. many Indeed/Monster postings)', 'free key: developer.adzuna.com'], ['usajobs', 'USAJOBS (federal government)', 'free key: developer.usajobs.gov']].map(([k, l, h]) =>
      `<label class="check" style="margin-bottom:8px"><input type="checkbox" data-b="${k}" ${be[k] !== false ? 'checked' : ''}><span><b>${l}</b> ${h ? `<span class="small muted">— ${h}</span>` : ''}</span></label>`).join('')}
    <div class="form-grid" style="grid-template-columns:1fr 1fr;margin-top:10px">
      <label class="f">Adzuna App ID<input id="azi" value="${esc(sk.adzuna_id || '')}"></label><label class="f">Adzuna App Key ${sk.has_adzuna ? '✅' : ''}<input id="azk" type="password" placeholder="${sk.has_adzuna ? 'saved' : ''}"></label>
      <label class="f">USAJOBS email<input id="uje" value="${esc(sk.usajobs_email || '')}"></label><label class="f">USAJOBS API key ${sk.has_usajobs ? '✅' : ''}<input id="ujk" type="password" placeholder="${sk.has_usajobs ? 'saved' : ''}"></label></div>
    <button class="btn primary" id="svb">Save sources</button>
    <div class="callout small" style="margin-top:12px"><b>LinkedIn & Indeed:</b> their terms forbid automated scraping and they block bots, which can get your account restricted. Instead, browse them normally and click the <b>Save to JobPilot</b> button (Settings → Browser button) on any job — it's captured, scored and tailored instantly.</div>
  </div>
  <div class="card"><h2>Add a company</h2><p class="small muted">Paste the company's careers link. Works with Greenhouse, Lever, Ashby, SmartRecruiters and Workday (used by most US employers).</p>
    <div class="row"><input id="cu" placeholder="e.g. https://boards.greenhouse.io/acme or https://acme.wd5.myworkdayjobs.com/External" class="grow"><input id="cn" placeholder="Name" style="max-width:150px"><button class="btn primary" id="ca" data-busy="Checking...">Add</button></div>
    <p class="small muted">Tip: open a company's “Careers” page, click any job, and copy the link from the address bar.</p></div></div>
  <div class="card" style="margin-top:16px"><h2>Companies tracked (${list.length})</h2><table><tr><th>On</th><th>Company</th><th>Platform</th><th>Last check</th><th></th></tr>
    ${list.map(c => `<tr><td><input type="checkbox" data-c="${c.id}" ${c.enabled ? 'checked' : ''} style="width:auto"></td><td><b>${esc(c.name)}</b></td><td>${esc(c.ats)}</td>
      <td class="small ${String(c.last_status || '').startsWith('error') ? '' : 'muted'}" style="${String(c.last_status || '').startsWith('error') ? 'color:#b91c1c' : ''}">${esc(c.last_status || 'not checked yet')} ${c.last_scraped ? '· ' + ago(c.last_scraped) : ''}</td>
      <td><button class="btn sm ghost danger" data-x="${c.id}">Remove</button></td></tr>`).join('')}</table></div>`;
  $('#svb').onclick = async () => {
    const b = {}; $$('[data-b]', m).forEach(c => b[c.dataset.b] = c.checked);
    const keys = { adzuna_id: $('#azi').value.trim(), usajobs_email: $('#uje').value.trim() };
    if ($('#azk').value) keys.adzuna_key = $('#azk').value; if ($('#ujk').value) keys.usajobs_key = $('#ujk').value;
    await api('/api/settings', { method: 'POST', body: { boards_enabled: b, source_keys: keys } }); toast('Saved.'); route();
  };
  $('#ca').onclick = e => busy(e.currentTarget, async () => { const r = await api('/api/companies', { method: 'POST', body: { url: $('#cu').value, name: $('#cn').value } }); toast(`Added (${r.ats}) — ${r.open_roles} open roles.`); route(); });
  $$('[data-c]', m).forEach(c => c.onchange = () => api(`/api/companies/${c.dataset.c}`, { method: 'POST', body: { enabled: c.checked } }));
  $$('[data-x]', m).forEach(b => b.onclick = async () => { await api(`/api/companies/${b.dataset.x}`, { method: 'DELETE' }); route(); });
}

/* ------------------------------------------------------------------ playbook */
const PLAYBOOK = {
  intl_masters: ['International Master’s graduate (F-1 OPT / STEM OPT)', [
    '<b>Watch your unemployment clock.</b> OPT allows 90 days of unemployment (150 total with STEM OPT). Volunteer/part-time roles of 20+ hrs/week in your field count as employment — keep that as a safety net.',
    '<b>STEM OPT needs an E-Verify employer.</b> Before applying, check the company is enrolled (search “E-Verify employer search”). Big tech, consulting, banks and most mid-size companies are.',
    '<b>Target sponsors with a track record.</b> Look up a company’s H-1B filings on public LCA databases (e.g. h1bdata.info, myvisajobs.com). If they filed for your job title last year, your odds are good.',
    '<b>Cap-exempt employers</b> (universities, university-affiliated hospitals, non-profit research institutes) can sponsor H-1B any time of year with no lottery.',
    '<b>Don’t lead with visa status</b> in resumes or cover letters. Answer application questions truthfully: “authorized to work” = Yes on OPT; “will you require sponsorship in future” = Yes.',
    '<b>Don’t skip “no sponsorship” postings when you’re a strong fit.</b> It’s a policy, and hiring managers do make exceptions for the right candidate, especially with a referral. JobPilot flags these jobs instead of hiding them. Roles needing security clearance or US citizenship by law (defense, ITAR) are the exception, and JobPilot marks them separately.',
    '<b>Referrals matter even more for you.</b> Message alumni from your program at target companies: 3 sentences, specific role link, ask for a 15-min chat, not a job.',
    'Apply within <b>72 hours</b> of a posting going live — early applicants get screened first.',
  ]],
  new_grad: ['Recent college graduate', [
    '<b>One page, projects up front.</b> With limited experience, your projects, internships and leadership are the evidence. Put GPA if ≥ 3.3.',
    '<b>Search for “new grad”, “associate”, “analyst I”, “rotational program”, “early career”.</b> Many big companies run new-grad programs that open in Aug–Oct for the following year, with a smaller spring wave.',
    '<b>10–15 tailored applications a day</b> is a strong, sustainable pace. Mass-applying with one generic resume gets filtered by ATS.',
    '<b>Use your school’s career center and Handshake</b> — employers posting there are actively hiring your class.',
    '<b>Network every day:</b> 3–5 short LinkedIn notes to alumni and recruiters. Ask for advice, not a job.',
    '<b>Prepare a 30-second story:</b> who you are, what you built, what you want next. Practice it out loud.',
    'Expect 2–5% response from cold applications; 20–40% from referrals. Don’t take silence personally.',
  ]],
  laid_off: ['Experienced professional after a layoff', [
    '<b>First week admin:</b> file for unemployment insurance right away (benefits start from filing date), review severance terms before signing, and decide on COBRA vs. marketplace health insurance (you have 60 days to elect COBRA).',
    '<b>Frame it in one neutral sentence:</b> “My role was eliminated in a company-wide reduction affecting X people.” Layoffs are common and carry little stigma — don’t over-explain.',
    '<b>Your network is your fastest channel.</b> Tell former managers and peers you’re looking, with 2–3 target roles. Most experienced hires come through referrals.',
    '<b>Recruiters:</b> set LinkedIn “Open to Work” to recruiters-only if you prefer discretion; reply to every recruiter InMail within a day.',
    '<b>Aim for 5–8 high-fit applications a day</b> plus 5 networking touches. At your level, quality and warm intros beat volume.',
    '<b>Write a brag document</b> now while it’s fresh: projects, metrics, wins. It feeds your resume, interviews and salary negotiation.',
    '<b>Keep a routine</b> — fixed hours, exercise, a weekly review of this dashboard. Searches take 3–6 months on average; steady effort wins.',
  ]],
};
async function playbook(m) {
  const sit = S.state.profile.situation || 'new_grad';
  const keys = Object.keys(PLAYBOOK);
  const key = S.pb || (sit in PLAYBOOK ? sit : 'new_grad');
  m.innerHTML = `<h1>Recruiter playbook</h1><p class="sub">Advice from 25+ years of US recruiting, matched to your situation.</p>
    <div class="tabs">${keys.map(k => `<div class="tab ${k === key ? 'on' : ''}" data-k="${k}">${PLAYBOOK[k][0]}</div>`).join('')}</div>
    <div class="card"><ol class="playbook">${PLAYBOOK[key][1].map(x => `<li>${x}</li>`).join('')}</ol></div>
    <div class="grid g2" style="margin-top:16px"><div class="card"><h2>The weekly rhythm that gets offers</h2><ol class="playbook">
      <li><b>Mon–Thu:</b> morning — apply to the day's queue; afternoon — networking and follow-ups.</li><li><b>Fri:</b> interview prep (STAR stories, technical practice) and review this dashboard: which roles get responses? Double down on them.</li>
      <li><b>Response rate under 5% after 50 applications?</b> Your resume or target roles are off — rework the master resume or move to adjacent roles.</li>
      <li><b>Getting interviews but no offers?</b> Practice interviews out loud and ask for feedback.</li></ol></div>
    <div class="card"><h2>Follow-up template (send after 7 days)</h2><div class="jd" style="max-height:none">Hi [Name],

I applied for the [Role] position on [date] and wanted to reiterate my interest. My experience [one specific, relevant achievement] lines up closely with what your team needs for [something from the JD].

Would you be open to a brief conversation? Thank you for your time.

Best,
[Your name]</div></div></div>`;
  $$('.tab', m).forEach(t => t.onclick = () => { S.pb = t.dataset.k; playbook(m); });
}

/* ------------------------------------------------------------------ settings */
const SPONSOR_STATUSES = ['F-1 OPT', 'F-1 STEM OPT', 'H-1B', 'TN', 'Other visa'];
function bindProfile(el) {
  const wa = $('[data-k=work_auth]', el);
  wa.onchange = () => {
    $('[data-k=needs_sponsorship]', el).value = SPONSOR_STATUSES.includes(wa.value) ? 'yes' : 'no';
    $('[data-k=authorized]', el).value = 'yes';
    wa.style.borderColor = ''; wa.style.background = '';
  };
}
function checkProfile(p) {
  if (!p.first_name || !p.email) return 'Please add at least your name and email.';
  if (!p.work_auth) return 'Please choose your work authorization. Application forms ask about it, and the answer must be accurate.';
  return '';
}
function profileForm(p) {
  const opt = (arr, v) => arr.map(x => `<option ${x === v ? 'selected' : ''}>${x}</option>`).join('');
  const yn = v => `<option value="yes" ${v === 'yes' ? 'selected' : ''}>Yes</option><option value="no" ${v === 'no' ? 'selected' : ''}>No</option>`;
  const dec = (label, k) => `<label class="f">${label}<select data-k="${k}"><option value="decline">I don’t wish to answer</option>${opt(k === 'gender' ? ['Male', 'Female', 'Non-binary'] : k === 'veteran' ? ['I am not a protected veteran', 'I identify as a protected veteran'] : k === 'disability' ? ['No, I do not have a disability', 'Yes, I have a disability'] : k === 'hispanic' ? ['Yes', 'No'] : ['Asian', 'Black or African American', 'White', 'Hispanic or Latino', 'Two or more races', 'Native Hawaiian or Other Pacific Islander', 'American Indian or Alaska Native'], p[k])}</select></label>`;
  return `<div class="form-grid">
    ${[['first_name', 'First name'], ['last_name', 'Last name'], ['email', 'Email'], ['phone', 'Phone'], ['city', 'City'], ['state', 'State (e.g. TX)'], ['zip', 'ZIP'], ['linkedin', 'LinkedIn URL'], ['github', 'GitHub URL'], ['website', 'Portfolio / website']].map(([k, l]) => `<label class="f">${l}<input data-k="${k}" value="${esc(p[k] || '')}"></label>`).join('')}
    <label class="f">Your situation<select data-k="situation">${Object.entries(S.state.situations).map(([k, l]) => `<option value="${k}" ${k === p.situation ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
    <label class="f"><span>Work authorization <b style="color:#b91c1c">*</b></span><select data-k="work_auth" style="${p.work_auth ? '' : 'border-color:#f59e0b;background:#fffbeb'}"><option value="">— Choose your status —</option>${opt(['US Citizen', 'Green Card', 'F-1 OPT', 'F-1 STEM OPT', 'H-1B', 'H-4 EAD', 'Other EAD', 'TN', 'Other visa'], p.work_auth)}</select></label>
    <label class="f">Authorized to work in the US now?<select data-k="authorized">${yn(p.authorized || 'yes')}</select></label>
    <label class="f">Will need visa sponsorship (now or future)?<select data-k="needs_sponsorship">${yn(p.needs_sponsorship || (['F-1 OPT', 'F-1 STEM OPT', 'H-1B', 'TN', 'Other visa'].includes(p.work_auth) ? 'yes' : 'no'))}</select></label>
    <label class="f">Desired salary (what forms will say)<input data-k="salary" value="${esc(p.salary || '')}" placeholder="e.g. 85,000 or Open / negotiable"></label>
    <label class="f">Earliest start date<input data-k="start_date" value="${esc(p.start_date || '')}" placeholder="e.g. Immediately / 2 weeks notice"></label>
    <label class="f">Open to relocate?<select data-k="relocate">${yn(p.relocate || 'yes')}</select></label>
    <label class="f">Work style<select data-k="remote"><option value="any" ${p.remote === 'any' ? 'selected' : ''}>Any (remote, hybrid, onsite)</option><option value="remote" ${p.remote === 'remote' ? 'selected' : ''}>Remote only</option><option value="onsite" ${p.remote === 'onsite' ? 'selected' : ''}>Hybrid / onsite</option></select></label>
    <label class="f">Preferred locations (separate with ;)<input data-k="locations" value="${esc(p.locations || '')}" placeholder="New York, NY; Austin, TX; Remote"></label>
    <label class="f">How did you hear about us (default)<input data-k="hear_about" value="${esc(p.hear_about || 'LinkedIn')}"></label>
    ${dec('Gender (voluntary EEO)', 'gender')}${dec('Hispanic/Latino (voluntary)', 'hispanic')}${dec('Race (voluntary EEO)', 'race')}${dec('Veteran status (voluntary)', 'veteran')}${dec('Disability (voluntary)', 'disability')}
  </div>
  <label class="f">In your own words: what kind of job do you want? (helps role suggestions)<textarea data-k="target_notes" rows="3" placeholder="e.g. Data analyst or product analyst in fintech or healthcare. Open to NYC, NJ or remote.">${esc(p.target_notes || '')}</textarea></label>`;
}
const readForm = el => Object.fromEntries($$('[data-k]', el).map(i => [i.dataset.k, i.value.trim()]));

function aiForm(ai) {
  return `<div class="grid g3" style="margin-bottom:12px">${[['ollama', '🖥️ Free local AI (recommended)', 'Runs privately on this laptop with Ollama. No account, no cost, nothing leaves the computer.'],
    ['anthropic', '✨ Claude API', 'Your own Claude API key. Fastest and highest quality; pay-as-you-go (Haiku 5.5 is ~1–3 $/month).'],
    ['none', '⚙️ No AI', 'Built-in recruiter rules only. Everything works; resumes are tailored by keyword matching.']].map(([k, t, d]) =>
    `<label class="card tight check" style="${ai.provider === k ? 'border-color:#818cf8;background:#fafaff' : ''}"><input type="radio" name="prov" value="${k}" ${ai.provider === k ? 'checked' : ''}><span><b>${t}</b><div class="small muted">${d}</div></span></label>`).join('')}</div>
    <div id="provBox"></div>`;
}
function bindAi(el, ai) {
  let olModel = ai.ollama_model;
  const ollamaPanel = async () => {
    const box = $('#olStatus', el); if (!box) return;
    const st = await api('/api/ollama/status').catch(() => ({ running: false }));
    const p = st.pull || {};
    if (!st.running) {
      box.innerHTML = `<div class="callout warn"><b>Ollama isn't installed or running yet.</b><ol style="margin:6px 0 0 18px;padding:0">
        <li>Click <b>Download Ollama</b>, run the installer (Windows/Mac, ~1 minute). It starts by itself in the background.</li>
        <li>Come back here and click <b>Check again</b>.</li></ol>
        <div class="row" style="margin-top:8px"><a class="btn primary sm" href="https://ollama.com/download" target="_blank">⬇️ Download Ollama</a><button class="btn sm" id="olRe">Check again</button></div></div>`;
    } else if (p.running && p.model === olModel) {
      const pct = p.total ? Math.round(100 * p.completed / p.total) : 0;
      box.innerHTML = `<div class="callout">Downloading <b>${esc(olModel)}</b>… ${pct}% <span class="muted small">(${esc(p.status)})</span><div class="bar"><div style="width:${pct}%"></div></div></div>`;
      setTimeout(ollamaPanel, 1500);
    } else if (!st.model_ready) {
      box.innerHTML = `<div class="callout warn">Ollama ${esc(st.version)} is running ✅ — the model <b>${esc(olModel)}</b> isn't downloaded yet (one time, a few GB).
        ${p.error ? `<div style="color:#b91c1c">${esc(p.error)}</div>` : ''}<div class="row" style="margin-top:8px"><button class="btn primary sm" id="olPull">⬇️ Download ${esc(olModel)}</button></div></div>`;
    } else {
      box.innerHTML = `<div class="callout">✅ Ready — Ollama ${esc(st.version)} with <b>${esc(olModel)}</b>. A tailored resume takes about 1–3 minutes on a laptop; Autopilot does this in the background.</div>`;
    }
    if ($('#olRe', el)) $('#olRe', el).onclick = ollamaPanel;
    if ($('#olPull', el)) $('#olPull', el).onclick = async () => {
      await api('/api/settings', { method: 'POST', body: { ai: { provider: 'ollama', ollama_model: olModel } } });
      await api('/api/ollama/pull', { method: 'POST', body: { model: olModel } }); setTimeout(ollamaPanel, 800);
    };
  };
  const box = () => {
    const p = $('input[name=prov]:checked', el).value;
    $$('input[name=prov]', el).forEach(r => { const c = r.closest('label'); c.style.borderColor = r.checked ? '#818cf8' : ''; c.style.background = r.checked ? '#fafaff' : ''; });
    $('#provBox', el).innerHTML = p === 'anthropic' ? `<div class="form-grid" style="grid-template-columns:2fr 1fr"><label class="f">Claude API key ${ai.has_key ? '✅ saved' : ''}<input id="aiKey" type="password" placeholder="${ai.has_key ? '•••••••• (leave blank to keep)' : 'sk-ant-...'}"></label>
      <label class="f">Model<select id="aiModel">${S.state.models.map(([id, l]) => `<option value="${id}" ${id === ai.model ? 'selected' : ''}>${l}</option>`).join('')}</select></label></div>
      <p class="small muted">Get a key: sign in at <b>console.anthropic.com</b> → Settings → API keys → Create key, then add a small prepaid credit (e.g. $10). The key is stored in your computer's secure credential store, never in a file.</p>`
      : p === 'ollama' ? `<div class="form-grid" style="grid-template-columns:2fr 1fr"><label class="f">Local model<select id="olModel">${S.state.ollama_models.map(([id, l]) => `<option value="${id}" ${id === olModel ? 'selected' : ''}>${l}</option>`).join('')}${S.state.ollama_models.some(([id]) => id === olModel) ? '' : `<option selected>${esc(olModel)}</option>`}</select></label>
      <label class="f">Ollama address<input id="olUrl" value="${esc(ai.ollama_url)}"></label></div><div id="olStatus"><span class="spin"></span> Checking Ollama…</div>` : '';
    if (p === 'ollama') { $('#olModel', el).onchange = e => { olModel = e.target.value; api('/api/settings', { method: 'POST', body: { ai: { ollama_model: olModel } } }).then(ollamaPanel); }; ollamaPanel(); }
  };
  $$('input[name=prov]', el).forEach(r => r.onchange = box); box();
  return () => {
    const p = $('input[name=prov]:checked', el).value, out = { provider: p };
    if (p === 'anthropic') { out.model = $('#aiModel').value; if ($('#aiKey').value) out.api_key = $('#aiKey').value; }
    if (p === 'ollama') { out.ollama_url = $('#olUrl').value; out.ollama_model = $('#olModel').value; }
    return out;
  };
}
function gmailForm(g) {
  return `<div class="form-grid" style="grid-template-columns:1fr 1fr"><label class="f">Gmail address<input id="gAddr" value="${esc(g.address || '')}" placeholder="you@gmail.com"></label>
    <label class="f">Google App Password ${g.connected ? '✅ saved' : ''}<input id="gPw" type="password" placeholder="${g.connected ? 'leave blank to keep' : '16 letters'}"></label></div>
    <details class="small"><summary><b>How to get an App Password (2 minutes)</b></summary><ol>
    <li>Turn on 2-Step Verification: myaccount.google.com → Security.</li><li>Go to myaccount.google.com/apppasswords.</li><li>Name it “JobPilot” → Create → copy the 16-letter password here.</li></ol>
    JobPilot only <b>reads</b> your inbox (read-only), only looks at job-related emails, and the password is stored in your computer's secure credential store. Revoke it any time on that same page.</details>`;
}
function autopilotForm(a) {
  return `<label class="check" style="margin-bottom:10px"><input type="checkbox" id="apOn" ${a.enabled ? 'checked' : ''}><span><b>Autopilot</b> — every few hours, find new jobs, pick the best matches and prepare tailored resumes + cover letters automatically.</span></label>
    <div class="form-grid"><label class="f">Daily target (applications/day)<input id="apT" type="number" min="1" max="60" value="${a.daily_target ?? 15}"></label>
    <label class="f">Only jobs with score ≥<input id="apS" type="number" min="0" max="100" value="${a.min_score ?? 60}"></label>
    <label class="f">Search every (hours)<input id="apH" type="number" min="2" max="72" value="${a.every_hours ?? 12}"></label></div>
    <label class="check" style="margin-bottom:8px"><input type="checkbox" id="apA" ${a.auto_apply ? 'checked' : ''}><span><b>Also open & auto-fill applications</b> in the JobPilot browser window (batch of <input id="apB" type="number" min="1" max="10" value="${a.batch ?? 5}" style="width:60px;padding:2px 6px">).</span></label>
    <label class="f" style="max-width:520px">Jobs that mention sponsorship limits<select id="apSp">
      <option value="include" ${(a.sponsorship_mode || 'include') === 'include' ? 'selected' : ''}>Include them like any other job (recommended: strong fits get exceptions)</option>
      <option value="deprioritize" ${a.sponsorship_mode === 'deprioritize' ? 'selected' : ''}>Include, but rank them a little lower</option>
      <option value="hide" ${a.sponsorship_mode === 'hide' ? 'selected' : ''}>Hide them</option></select></label>
    <label class="check"><input type="checkbox" id="apX" ${a.auto_submit ? 'checked' : ''}><span><b>Auto-submit</b> when every required field is filled and no CAPTCHA appears. <span class="muted">Off = you review each form and click Submit yourself (recommended for your first week).</span></span></label>
    <label class="check"><input type="checkbox" id="apAg" ${a.ai_agent !== false ? 'checked' : ''}><span><b>🤖 AI apply agent</b> answers the questions the profile doesn't cover (custom screening questions, dropdowns, "why this company"), page by page through multi-step forms. Every answer is logged on the application so you can check it. <span class="muted">Uses your AI setting; it leaves a question blank for you rather than guess a fact.</span></span></label>
    <label class="check"><input type="checkbox" id="apAc" ${a.auto_accounts !== false ? 'checked' : ''}><span><b>🔑 Create career-site accounts for me</b> (Workday, iCIMS, Taleo…). When a company's site needs an account, JobPilot signs up with your email, a strong unique password it stores in this computer's secure store, and accepts that site's candidate terms. It reads the verification email from Gmail. <span class="muted">Needs Gmail connected. You can see every account and password below.</span></span></label>
    <div class="card tight" style="margin-top:10px;border-color:#fcd34d;background:#fffbeb">
      <label class="check"><input type="checkbox" id="apLi" ${a.linkedin_assist ? 'checked' : ''}><span><b>LinkedIn Easy Apply assist</b> (off by default). For LinkedIn jobs you save with the <i>Save to JobPilot</i> button, JobPilot opens Easy Apply, fills every step, and <b>stops at the final review so you click "Submit application" yourself</b>.</span></label>
      <div class="small" style="margin:6px 0 0 26px;color:#92400e">⚠️ LinkedIn's User Agreement does not allow automated tools, and LinkedIn can restrict accounts it thinks are automated. Keep the daily limit low and stay at the computer while it runs. You use this at your own risk.</div>
      <label class="f" style="margin:8px 0 0 26px;max-width:260px">LinkedIn applications per day (max 25)<input id="apLiCap" type="number" min="1" max="25" value="${a.linkedin_daily_cap ?? 10}"></label>
    </div>`;
}
const readAutopilot = () => ({ enabled: $('#apOn').checked, daily_target: +$('#apT').value, min_score: +$('#apS').value, every_hours: +$('#apH').value, auto_apply: $('#apA').checked, batch: +$('#apB').value, auto_submit: $('#apX').checked, sponsorship_mode: $('#apSp').value, ai_agent: $('#apAg').checked, auto_accounts: $('#apAc').checked, linkedin_assist: $('#apLi').checked, linkedin_daily_cap: Math.min(25, Math.max(1, +$('#apLiCap').value || 10)) });

async function settings(m) {
  const st = S.state, bank = await api('/api/answers'), accts = await api('/api/accounts');
  const origin = location.origin;
  const bm = `javascript:(function(){var w=window.open('${origin}/capture','jobpilot','width=560,height=760');var q=function(s){var e=document.querySelector(s);return e?e.innerText.trim():''};var ld=[].map.call(document.querySelectorAll('script[type="application/ld+json"]'),function(s){return '<script type="application/ld+json">'+s.textContent+'</scr'+'ipt>'}).join('');var d={type:'jobpilot',url:location.href,title:document.title,jt:q('.job-details-jobs-unified-top-card__job-title, .jobsearch-JobInfoHeader-title, h1'),jc:q('.job-details-jobs-unified-top-card__company-name, [data-testid=inlineHeader-companyName], [data-company-name]'),text:(document.querySelector('#job-details, .jobs-description, #jobDescriptionText, main')||document.body).innerText.slice(0,60000),ld:ld};var t=setInterval(function(){try{w.postMessage(d,'*')}catch(e){}},400);window.addEventListener('message',function(e){if(e.data==='jobpilot-got')clearInterval(t)});setTimeout(function(){clearInterval(t)},15000)})();`;
  m.innerHTML = `<h1>Settings</h1><p class="sub">Everything is saved on this computer in <code>${esc(st.data_dir)}</code>.</p>
  <div class="card"><h2>👤 Your profile & application answers</h2><div id="pf">${profileForm(st.profile)}</div><button class="btn primary" id="svp">Save profile</button></div>
  <div class="card" style="margin-top:16px"><h2>✨ AI</h2><div id="ai">${aiForm(st.ai)}</div><div class="row"><button class="btn primary" id="sva">Save</button><button class="btn" id="tst" data-busy="Testing...">Test connection</button></div></div>
  <div class="card" style="margin-top:16px"><h2>✉️ Gmail</h2>${gmailForm(st.gmail)}<div class="row" style="margin-top:10px"><button class="btn primary" id="svg" data-busy="Connecting...">Save & check email</button>${st.gmail.connected ? '<button class="btn danger" id="dcg">Disconnect</button>' : ''}</div></div>
  <div class="card" style="margin-top:16px"><h2>🤖 Autopilot</h2>${autopilotForm(st.autopilot)}<div class="row" style="margin-top:10px"><button class="btn primary" id="svap">Save</button><button class="btn" id="runap">Run once now</button></div></div>
  <div class="card" style="margin-top:16px"><h2>🔖 Browser button: “Save to JobPilot”</h2>
    <p>Drag this button to your browser's bookmarks bar: <a class="bookmarklet" href="${esc(bm)}" onclick="event.preventDefault();toast('Drag me to the bookmarks bar (Ctrl+Shift+B shows it).')">➕ Save to JobPilot</a></p>
    <p class="small muted">Then, on any job page (LinkedIn, Indeed, Glassdoor, a company site), click it. A small window shows the job; click <b>Save & tailor</b>. JobPilot must be running.</p></div>
  <div class="card" style="margin-top:16px"><h2>🔑 Career-site accounts</h2><p class="small muted">Accounts JobPilot created on company career sites. Passwords stay in this computer's secure credential store; click Show to see one (e.g. to sign in yourself).</p>
    ${accts.length ? `<table class="tbl"><tr><th>Site</th><th>Company</th><th>Email</th><th>Created</th><th></th></tr>${accts.map(a => `<tr><td>${esc(a.host)}</td><td>${esc(a.company || '')}</td><td>${esc(a.email)}</td><td>${new Date(a.created).toLocaleDateString()} ${a.verified ? '✅' : '<span class="muted small">not verified yet</span>'}</td>
      <td class="row" style="gap:6px"><button class="btn sm" data-show="${esc(a.host)}">Show password</button><button class="btn sm danger" data-forget="${esc(a.host)}">Forget</button></td></tr>`).join('')}</table>` : '<p class="muted">None yet. They appear here when a company site needs an account.</p>'}</div>
  <div class="card" style="margin-top:16px"><h2>💬 Answer bank</h2><p class="small muted">Answers to custom application questions. JobPilot reuses them when a form asks something similar. AI-written answers are added here automatically so you can review them.</p>
    <div id="bank">${bank.map((b, i) => bankRow(b, i)).join('')}</div><div class="row"><button class="btn" id="addq">+ Add question</button><button class="btn primary" id="svq">Save answers</button></div></div>
  <div class="card" style="margin-top:16px"><h2>🛟 Help & updates</h2>
    <p>You're on <b>JobPilot ${esc(st.version || '')}</b>.</p>
    <p><b>Something not working?</b> Describe it in one line, download the problem report, and email it to the person who gave you JobPilot.
      <span class="small muted">The report has the app's error log and settings, but not your resume, answers, emails or passwords.</span></p>
    <div class="row"><input id="rpNote" placeholder="What went wrong? e.g. 'Workday application at Acme got stuck on page 2'" style="flex:1;min-width:280px"><a class="btn primary" id="rpBtn" href="/api/report">⬇️ Download problem report</a></div>
    <p class="small muted" style="margin-top:10px"><b>Got a new version?</b> Close JobPilot, unzip the new version (anywhere, e.g. replace the old folder), and double-click the Start file. Your data is kept in <code>${esc(st.data_dir)}</code>, outside the app folder, so nothing is lost.</p></div>
  <div class="card" style="margin-top:16px"><h2>💾 Your data</h2><div class="row"><a class="btn" href="/api/export">⬇️ Export everything (CSV + all resumes)</a></div>
    <p class="small muted">To back up or move to a new laptop, copy the whole <code>data</code> folder. To start fresh, close JobPilot and delete it.</p></div>`;
  bindProfile($('#pf'));
  $('#svp').onclick = async () => { const p = readForm($('#pf')); const bad = checkProfile(p); if (bad) return toast(bad, true); await api('/api/profile', { method: 'POST', body: p }); toast('Profile saved.'); };
  const getAi = bindAi($('#ai'), st.ai);
  $('#sva').onclick = async () => { await api('/api/settings', { method: 'POST', body: { ai: getAi() } }); toast('AI settings saved.'); route(); };
  $('#tst').onclick = e => busy(e.currentTarget, async () => { await api('/api/settings', { method: 'POST', body: { ai: getAi() } }); const r = await api('/api/ai/test', { method: 'POST' }); r.ok ? toast('Connected ✅ — AI replied: ' + r.reply) : toast(r.error, true); });
  $('#svg').onclick = e => busy(e.currentTarget, async () => { const g = { address: $('#gAddr').value.trim() }; if ($('#gPw').value) g.app_password = $('#gPw').value; await api('/api/settings', { method: 'POST', body: { gmail: g } }); const r = await api('/api/gmail/sync', { method: 'POST', body: { days: 45 } }); r.ok ? toast(`Gmail connected ✅ ${r.scanned} emails checked, ${r.matched} linked.`) : toast(r.error, true); route(); });
  if ($('#dcg')) $('#dcg').onclick = async () => { await api('/api/settings', { method: 'POST', body: { gmail: { address: '', app_password: '' } } }); route(); };
  $('#svap').onclick = async () => { await api('/api/settings', { method: 'POST', body: { autopilot: readAutopilot() } }); toast('Autopilot saved.'); };
  $('#runap').onclick = async () => { await api('/api/settings', { method: 'POST', body: { autopilot: readAutopilot() } }); await api('/api/autopilot/run', { method: 'POST' }); toast('Autopilot running in the background. Watch the dashboard.'); };
  $$('[data-show]').forEach(b => b.onclick = async () => { const r = await api('/api/accounts/reveal', { method: 'POST', body: { host: b.dataset.show } }); b.outerHTML = `<code style="user-select:all">${esc(r.password)}</code>`; });
  $$('[data-forget]').forEach(b => b.onclick = async () => { if (!confirm('Remove this saved account from JobPilot? (The account on the website itself is not deleted.)')) return; await api('/api/accounts/forget', { method: 'POST', body: { host: b.dataset.forget } }); route(); });
  $('#rpNote').oninput = e => $('#rpBtn').href = '/api/report?note=' + encodeURIComponent(e.target.value);
  $('#addq').onclick = () => $('#bank').insertAdjacentHTML('beforeend', bankRow({ q: '', a: '' }, $$('.bq').length));
  $('#svq').onclick = async () => { const items = $$('.bq').map(r => ({ q: $('.q', r).value, a: $('.a', r).value })); await api('/api/answers', { method: 'POST', body: items }); toast('Answers saved.'); };
}
const bankRow = b => `<div class="bq grid" style="grid-template-columns:1fr 2fr;gap:8px;margin-bottom:8px"><input class="q" value="${esc(b.q)}" placeholder="Question (e.g. Why do you want to work here?)"><textarea class="a" rows="2" placeholder="Your answer">${esc(b.a)}</textarea></div>`;

/* ------------------------------------------------------------------ onboarding wizard */
async function wizard(step) {
  S.state = await api('/api/state');
  const N = 6;
  $('#root').innerHTML = `<main style="height:100vh"><div class="wizard"><div class="hero"><h1>🚀 Welcome to JobPilot</h1><p>Your personal job-search copilot. It finds jobs that fit you, tailors your resume for each one, fills in applications, and tracks every reply. Everything stays on this laptop.</p></div>
    <div class="steps">${Array.from({ length: N }, (_, i) => `<div class="step ${i <= step ? 'on' : ''}"></div>`).join('')}</div><div class="card" id="w"></div></div></main>`;
  const w = $('#w');
  const nav = (back, nextLabel = 'Continue →') => `<div class="row between" style="margin-top:18px">${back ? `<button class="btn" id="wb">← Back</button>` : '<span></span>'}<button class="btn primary" id="wn" data-busy="Working...">${nextLabel}</button></div>`;
  const bindBack = () => { if ($('#wb')) $('#wb').onclick = () => wizard(step - 1); };

  if (step === 0) {
    w.innerHTML = `<h2>Step 1 · Upload your resume</h2><p class="sub">PDF or Word. We'll read it and fill in as much as we can.</p>
      <label class="drop" id="dz"><input type="file" id="f" accept=".pdf,.docx,.txt" hidden><div style="font-size:34px">📄</div><b>Click to choose your resume</b><div class="muted">or drag & drop it here</div></label>
      <div id="res" style="margin-top:12px">${S.state.has_resume ? '<div class="callout">✅ Resume already uploaded. Upload again to replace it, or continue.</div>' : ''}</div>${nav(false)}`;
    const up = async file => { $('#res').innerHTML = '<span class="spin"></span> Reading your resume...'; const fd = new FormData(); fd.append('file', file);
      try { const r = await api('/api/resume/upload', { method: 'POST', body: fd }); $('#res').innerHTML = `<div class="callout">✅ Read ${r.chars.toLocaleString()} characters from <b>${esc(file.name)}</b>.</div>`; S.state.has_resume = true; }
      catch (e) { $('#res').innerHTML = `<div class="callout warn">${esc(e.message)}</div>`; } };
    $('#f').onchange = e => up(e.target.files[0]);
    const dz = $('#dz'); dz.ondragover = e => { e.preventDefault(); dz.classList.add('hover'); }; dz.ondragleave = () => dz.classList.remove('hover');
    dz.ondrop = e => { e.preventDefault(); dz.classList.remove('hover'); up(e.dataTransfer.files[0]); };
    $('#wn').onclick = () => S.state.has_resume ? wizard(1) : toast('Please upload your resume first.', true);
  }
  if (step === 1) {
    w.innerHTML = `<h2>Step 2 · About you</h2><p class="sub">These answers fill in application forms for you, so you never type them again. Check what we pre-filled from your resume.</p><div id="pf">${profileForm(S.state.profile)}</div>
      <div class="callout small">Voluntary EEO questions (gender, race, veteran, disability) default to “I don’t wish to answer”. They never affect hiring decisions legally, and you can change them.</div>${nav(true)}`;
    bindBack();
    bindProfile($('#pf'));
    $('#wn').onclick = async () => { const p = readForm($('#pf')); const bad = checkProfile(p); if (bad) return toast(bad, true); await api('/api/profile', { method: 'POST', body: p }); wizard(2); };
  }
  if (step === 2) {
    w.innerHTML = `<h2>Step 3 · Choose your AI helper</h2><p class="sub">AI writes stronger tailored resumes, cover letters and answers to application questions. The free local option keeps everything on this laptop. You can switch any time in Settings.</p><div id="ai">${aiForm(S.state.ai)}</div>${nav(true)}`;
    bindBack(); const get = bindAi($('#ai'), S.state.ai);
    $('#wn').onclick = e => busy(e.currentTarget, async () => {
      const ai = get(); await api('/api/settings', { method: 'POST', body: { ai } });
      if (ai.provider !== 'none') {
        e.currentTarget && (e.currentTarget.innerHTML = '<span class="spin"></span> Testing AI (first load can take ~1 min)...');
        const r = await api('/api/ai/test', { method: 'POST' });
        if (!r.ok) {
          if (!confirm(r.error + '\n\nContinue anyway? JobPilot uses its built-in rules until the AI is ready, then switches to AI automatically.')) return;
        } else toast('AI connected ✅');
      }
      wizard(3);
    });
  }
  if (step === 3) {
    w.innerHTML = `<h2>Step 4 · Your master resume</h2><p class="sub">We turn your CV into a clean, ATS-friendly master resume. Every job gets a tailored copy of it.</p>
      <div id="mr">${S.state.has_master ? '' : '<div class="empty"><span class="spin"></span> Building your master resume...</div>'}</div>${nav(true)}`;
    bindBack();
    const show = async () => { const sc = await api('/api/master/score');
      $('#mr').innerHTML = `<div class="grid" style="grid-template-columns:1fr 2fr"><div><div class="card tight"><h3>Recruiter check: ${sc.score}/100</h3>${sc.checks.map(c => `<div class="small">${c.ok ? '✅' : '⚠️'} ${esc(c.label)}</div>`).join('')}</div>
        <p class="small muted">You can edit everything later on the <b>Master resume</b> page.</p><button class="btn sm" id="rbm">↻ Rebuild</button></div><iframe class="preview" style="height:620px" src="/api/master/preview?t=${Date.now()}"></iframe></div>`;
      $('#rbm').onclick = e => busy(e.currentTarget, async () => { await api('/api/master/build', { method: 'POST' }); show(); }); };
    if (!S.state.has_master) { try { const r = await api('/api/master/build?fast=1', { method: 'POST' }); toast(r.polishing ? 'Built ✅ Your free local AI is polishing it in the background (about 5 minutes). The improved version appears on the Master resume page.' : (r.mode === 'ai' ? 'Built with AI ✨' : 'Built with built-in rules')); S.state.background = { master: !!r.polishing }; } catch (e) { toast(e.message, true); } }
    show();
    $('#wn').onclick = () => wizard(4);
  }
  if (step === 4) {
    w.innerHTML = `<h2>Step 5 · Roles that fit you</h2><p class="sub">The 30 US job titles your background fits best — core, adjacent and stretch. The top 8 are pre-selected; adjust any time on the Target roles page.</p>
      <div id="rl"><div class="empty"><span class="spin"></span> Thinking like a recruiter...</div></div>${nav(true)}`;
    bindBack();
    let roles = S.state.has_roles ? await api('/api/roles') : (await api('/api/roles/suggest?fast=' + (S.state.background?.master ? 1 : 0), { method: 'POST' }).catch(e => { toast(e.message, true); return { roles: [] }; })).roles;
    const draw = () => $('#rl').innerHTML = `<div class="grid g3">${roles.map((r, i) => `<label class="card tight check" style="${r.selected ? 'border-color:#818cf8;background:#fafaff' : ''}"><input type="checkbox" data-i="${i}" ${r.selected ? 'checked' : ''}>
      <span><b>${esc(r.title)}</b> <span class="chip ${r.fit >= 75 ? 'ok' : 'warn'}">${r.fit}%</span><div class="small muted">${esc(r.tier || '')} · ${esc(r.why || '').slice(0, 110)}</div></span></label>`).join('')}</div>`;
    draw();
    $('#rl').onchange = e => { if (e.target.dataset.i) { roles[+e.target.dataset.i].selected = e.target.checked; draw(); } };
    $('#wn').onclick = async () => { if (!roles.some(r => r.selected)) return toast('Pick at least one role.', true); await api('/api/roles', { method: 'POST', body: roles }); wizard(5); };
  }
  if (step === 5) {
    w.innerHTML = `<h2>Step 6 · Email tracking & autopilot</h2><p class="sub">Both optional — you can set them up later in Settings.</p>
      <h3>✉️ Gmail (to track confirmations, interviews and rejections automatically)</h3>${gmailForm(S.state.gmail)}
      <h3 style="margin-top:18px">🤖 Autopilot</h3>${autopilotForm(S.state.autopilot)}${nav(true, '🚀 Finish & find my first jobs')}`;
    bindBack();
    $('#wn').onclick = e => busy(e.currentTarget, async () => {
      const g = { address: $('#gAddr').value.trim() }; if ($('#gPw').value) g.app_password = $('#gPw').value;
      await api('/api/settings', { method: 'POST', body: { gmail: g, autopilot: readAutopilot() } });
      await api('/api/profile', { method: 'POST', body: { finish_onboarding: true } });
      await api('/api/jobs/discover', { method: 'POST' });
      S.discoveryRunning = true; location.hash = '#jobs'; window.onhashchange = route; route();
      toast('Searching for your first jobs — results appear as they come in.');
    });
  }
}

boot();
