// Shared state and helpers, the applications view, and routing. The LaTeX resumes live in resumes.js.
const App = (() => {
  const STATUSES = ['Applied', 'Interviewing', 'Offer', 'Rejected'];
  const METHODS = ['Company website', 'LinkedIn Easy Apply', 'Email', 'Referral', 'Recruiter', 'Job board'];
  const SOURCES = ['LinkedIn', 'Indeed', 'Glassdoor', 'Company website', 'Friend / referral', 'Recruiter'];

  const state = { apps: [], cvs: new Map(), resumes: [], query: '', filter: 'All', editingId: null, openId: null, pendingFile: null };

  const $ = (sel, el = document) => el.querySelector(sel);
  const els = {
    mainView: $('#mainView'), appsView: $('#appsView'), resumesView: $('#resumesView'), jobsView: $('#jobsView'), editorView: $('#editorView'),
    list: $('#list'), stats: $('#stats'), filters: $('#filters'), search: $('#search'),
    formDialog: $('#formDialog'), form: $('#appForm'), formTitle: $('#formTitle'), statusRadios: $('#statusRadios'),
    cvFile: $('#cvFile'), drop: $('#drop'), cvPicked: $('#cvPicked'), cvExisting: $('#cvExisting'), cvExistingField: $('#cvExistingField'),
    accountBtn: $('#accountBtn'), adminBtn: $('#adminBtn'), accountAvatar: $('#accountAvatar'),
    phoneBtn: $('#phoneBtn'), phoneDialog: $('#phoneDialog'), phoneQr: $('#phoneQr'), phoneLink: $('#phoneLink'), phoneCopy: $('#phoneCopy'),
    detailDialog: $('#detailDialog'), detail: $('#detail'), toast: $('#toast'),
  };

  // ---------- helpers ----------
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const uid = () => (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2));
  const slug = (s) => s.toLowerCase();
  // Rejected has two kinds: before an interview (the default) and after one.
  const statusLabel = (a) => (a.status === 'Rejected' && a.rejectedAfterInterview ? 'Rejected after interview' : a.status);

  function isoDaysAgo(n) {
    const d = new Date();
    d.setDate(d.getDate() - n);
    d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
    return d.toISOString().slice(0, 10);
  }
  const fmtDate = (iso) => (iso ? new Date(iso + 'T00:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '—');
  function ago(iso) {
    if (!iso) return '';
    const days = Math.round((new Date(isoDaysAgo(0) + 'T00:00:00') - new Date(iso + 'T00:00:00')) / 864e5);
    if (days < 0) return 'Upcoming';
    if (days === 0) return 'Today';
    if (days === 1) return 'Yesterday';
    if (days < 7) return `${days} days ago`;
    if (days < 30) return `${Math.floor(days / 7)} wk ago`;
    return `${Math.floor(days / 30)} mo ago`;
  }
  function agoTime(ms) {
    if (!ms) return '';
    const min = Math.round((Date.now() - ms) / 60000);
    if (min < 1) return 'just now';
    if (min < 60) return `${min} min ago`;
    const h = Math.round(min / 60);
    if (h < 24) return `${h} h ago`;
    const d = new Date(ms);
    d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
    return ago(d.toISOString().slice(0, 10)).toLowerCase();
  }
  const fmtSize = (b) => (b < 1024 ? `${b} B` : b < 1048576 ? `${Math.round(b / 1024)} KB` : `${(b / 1048576).toFixed(1)} MB`);
  // Avatar colors stay in the pink–purple range (hues 270–350).
  const hue = (s) => 270 + ([...(s || '')].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7) % 80);
  const initial = (s) => ([...s.trim()][0] || '?').toUpperCase();
  const appById = (id) => state.apps.find((a) => a.id === id);
  const safeUrl = (u) => /^https?:\/\//i.test(u || '');

  const icon = {
    file: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M12 2.5H6a1.5 1.5 0 0 0-1.5 1.5v12A1.5 1.5 0 0 0 6 17.5h8a1.5 1.5 0 0 0 1.5-1.5V6Z"/><path d="M12 2.5V6h3.5"/></svg>',
    tex: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M12 2.5H6a1.5 1.5 0 0 0-1.5 1.5v12A1.5 1.5 0 0 0 6 17.5h8a1.5 1.5 0 0 0 1.5-1.5V6Z"/><path d="M12 2.5V6h3.5M8 11l-1.5 1.5L8 14m4-3 1.5 1.5L12 14"/></svg>',
    close: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="m5 5 10 10M15 5 5 15"/></svg>',
    check: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="m4.5 10.5 3.5 3.5 7.5-8"/></svg>',
    alert: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 6.5v4.5M10 14h.01"/></svg>',
  };

  let toastTimer;
  function toast(msg, kind = 'ok') {
    els.toast.innerHTML = `<span class="toast-check">${kind === 'error' ? icon.alert : icon.check}</span>${esc(msg)}`;
    els.toast.className = `toast ${kind === 'error' ? 'is-error' : ''}`;
    void els.toast.offsetWidth; // restart animation
    els.toast.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => els.toast.classList.remove('show'), kind === 'error' ? 4500 : 2200);
  }

  // Re-read everything from the server, so the page always matches what's saved.
  async function refresh() {
    const s = await API.state();
    state.apps = s.apps;
    state.cvs = new Map(s.cvs.map((c) => [c.id, c]));
    state.resumes = s.resumes;
    state.user = s.user;
    showAccount(s.user);
    render();
    Resumes.renderList();
    Jobs.render();
    if (state.openId && els.detailDialog.open) openDetail(state.openId);
  }

  // ---------- rendering ----------
  function render() {
    renderStats();
    renderFilters();
    renderList();
  }

  function renderStats() {
    const weekAgo = isoDaysAgo(6);
    const count = (s) => state.apps.filter((a) => a.status === s).length;
    const stats = [
      ['Total sent', state.apps.length],
      ['This week', state.apps.filter((a) => a.date >= weekAgo).length],
      ['Interviewing', count('Interviewing')],
      ['Offers', count('Offer')],
    ];
    els.stats.innerHTML = stats.map(([label, v]) => `<div class="stat"><div class="stat-v">${v}</div><div class="stat-l">${label}</div></div>`).join('');
  }

  function renderFilters() {
    els.filters.innerHTML = ['All', ...STATUSES]
      .map((s) => {
        const n = s === 'All' ? state.apps.length : state.apps.filter((a) => a.status === s).length;
        return `<button class="chip ${state.filter === s ? 'active' : ''}" data-filter="${s}" role="tab" aria-selected="${state.filter === s}">${s}<span>${n}</span></button>`;
      })
      .join('');
  }

  function visibleApps() {
    const q = state.query.trim().toLowerCase();
    return state.apps
      .filter((a) => state.filter === 'All' || a.status === state.filter)
      .filter((a) => !q || [a.company, a.title, a.method, a.source, a.notes].some((v) => (v || '').toLowerCase().includes(q)))
      .sort((a, b) => (b.date || '').localeCompare(a.date || '') || b.createdAt - a.createdAt);
  }

  function renderList() {
    if (!state.apps.length) {
      els.list.innerHTML = `
        <div class="empty">
          <div class="empty-art" aria-hidden="true"><span></span><span></span><span></span></div>
          <h3>No applications yet</h3>
          <p>Add the first place you sent your CV to, and you'll always know which version went where.</p>
          <button class="btn primary" data-action="new">Add your first application</button>
        </div>`;
      return;
    }
    const apps = visibleApps();
    if (!apps.length) {
      els.list.innerHTML = `<div class="empty small"><p>Nothing matches that. Try another search or filter.</p></div>`;
      return;
    }
    els.list.innerHTML = apps.map(cardHTML).join('');
  }

  function cardHTML(a) {
    const cv = state.cvs.get(a.cvId);
    const meta = [
      a.method && `<span>via <b dir="auto">${esc(a.method)}</b></span>`,
      a.source && `<span>found on <b dir="auto">${esc(a.source)}</b></span>`,
      cv && `<span class="meta-cv">${icon.file}<b dir="auto">${esc(cv.name)}</b></span>`,
    ].filter(Boolean);
    return `
      <button class="card" data-id="${a.id}" style="--hue:${hue(a.company)}">
        <span class="avatar">${esc(initial(a.company))}</span>
        <span class="card-main">
          <span class="card-head">
            <strong dir="auto">${esc(a.company)}</strong>
            <span class="status s-${slug(a.status)}">${statusLabel(a)}</span>
          </span>
          <span class="card-role" dir="auto">${esc(a.title)}</span>
          ${a.notes ? `<span class="card-notes" dir="auto">${esc(a.notes)}</span>` : ''}
          ${meta.length ? `<span class="card-meta">${meta.join('')}</span>` : ''}
        </span>
        <span class="card-date"><span>${fmtDate(a.date)}</span><small>${ago(a.date)}</small></span>
      </button>`;
  }

  function openDetail(id) {
    const a = appById(id);
    if (!a) return;
    state.openId = id;
    const cv = state.cvs.get(a.cvId);
    const tailored = state.resumes.filter((r) => r.appId === a.id).sort((x, y) => y.updatedAt - x.updatedAt);
    const section = (title, body) => (body ? `<section class="d-sec"><h4>${title}</h4><p class="prose" dir="auto">${esc(body)}</p></section>` : '');

    els.detail.innerHTML = `
      <header class="d-head" style="--hue:${hue(a.company)}">
        <span class="avatar lg">${esc(initial(a.company))}</span>
        <div>
          <h2 dir="auto">${esc(a.company)}</h2>
          <p dir="auto">${esc(a.title)}</p>
          ${safeUrl(a.link) ? `<a class="d-link" href="${esc(a.link)}" target="_blank" rel="noopener">Job posting ↗</a>` : ''}
        </div>
        <button class="icon-btn" data-close aria-label="Close">${icon.close}</button>
      </header>

      <label class="field d-notes"><span>Comments</span>
        <textarea data-notes rows="2" dir="auto" placeholder="Anything to remember: who you talked to, next steps, how it went…">${esc(a.notes || '')}</textarea></label>

      <div class="segmented d-status" role="radiogroup" aria-label="Status">
        ${STATUSES.map((s) => `<button class="seg s-${slug(s)} ${a.status === s ? 'on' : ''}" data-status="${s}" role="radio" aria-checked="${a.status === s}">${s}</button>`).join('')}
      </div>
      ${a.status === 'Rejected' ? `
      <div class="d-reject" role="radiogroup" aria-label="When">
        <button class="chip ${a.rejectedAfterInterview ? '' : 'active'}" data-after="0" role="radio" aria-checked="${!a.rejectedAfterInterview}">Before an interview</button>
        <button class="chip ${a.rejectedAfterInterview ? 'active' : ''}" data-after="1" role="radio" aria-checked="${!!a.rejectedAfterInterview}">After an interview</button>
      </div>` : ''}

      <section class="d-facts">
        <div><span>Submitted</span><b>${fmtDate(a.date)}</b><small>${ago(a.date)}</small></div>
        <div><span>How I applied</span><b dir="auto">${esc(a.method || '—')}</b></div>
        <div><span>Where I saw it</span><b dir="auto">${esc(a.source || '—')}</b></div>
      </section>

      <section class="d-sec">
        <h4>CV sent</h4>
        ${
          cv
            ? `<div class="file">
                 <span class="file-ic">${icon.file}</span>
                 <span class="file-name"><b dir="auto">${esc(cv.name)}</b><small>${fmtSize(cv.size)}</small></span>
                 <a class="btn sm" href="${API.cvUrl(cv.id)}" target="_blank" rel="noopener">Open</a>
                 <a class="btn sm ghost" href="${API.cvUrl(cv.id, true)}">Download</a>
               </div>`
            : `<p class="muted">No CV attached. <button class="link" data-action="edit">Add one</button></p>`
        }
      </section>

      <section class="d-sec">
        <h4>Tailored resume</h4>
        <div class="stack">
          ${tailored
            .map(
              (r) => `<a class="file file-link" href="#/resumes/${r.id}">
                  <span class="file-ic tex">${icon.tex}</span>
                  <span class="file-name"><b dir="auto">${esc(r.name)}</b><small>Edited ${agoTime(r.updatedAt)}</small></span>
                  <span class="btn sm">Open editor</span>
                </a>`
            )
            .join('')}
          <button class="btn sm ${tailored.length ? 'ghost' : ''} tailor-btn" data-action="tailor">
            ${tailored.length ? 'Tailor another version' : 'Tailor a resume for this job'}
          </button>
        </div>
      </section>

      ${section('About the company', a.companyDesc)}
      ${section('The role &amp; requirements', a.jobDesc)}

      <footer class="d-foot">
        <button class="btn ghost danger" data-action="delete">Delete</button>
        <button class="btn" data-action="edit">Edit</button>
      </footer>`;

    if (!els.detailDialog.open) els.detailDialog.showModal();
  }

  // ---------- form ----------
  // Options are "resume:<id>" (a LaTeX resume, attached as a PDF on save) or "cv:<id>" (a stored CV file).
  function renderCvChoices(selectedId) {
    const cvs = [...state.cvs.values()].sort((a, b) => b.addedAt - a.addedAt);
    const resumes = [...state.resumes].sort((a, b) => b.updatedAt - a.updatedAt);
    els.cvExistingField.hidden = !cvs.length && !resumes.length;
    els.cvExisting.innerHTML =
      `<option value="">No CV selected</option>` +
      (resumes.length
        ? `<optgroup label="My resumes (LaTeX)">${resumes
            .map((r) => {
              const app = appById(r.appId);
              const company = app?.company || r.jobCompany;
              return `<option value="resume:${r.id}">${esc(r.name)}${company ? ` · for ${esc(company)}` : ''} · edited ${agoTime(r.updatedAt)}</option>`;
            })
            .join('')}</optgroup>`
        : '') +
      (cvs.length
        ? `<optgroup label="CVs I've sent before">${cvs.map((c) => `<option value="cv:${c.id}">${esc(c.name)} · ${fmtSize(c.size)}</option>`).join('')}</optgroup>`
        : '');
    els.cvExisting.value = selectedId ? `cv:${selectedId}` : '';
  }

  // Make sure a resume's PDF reflects its latest edits before it's attached.
  async function ensureCompiled(resumeId) {
    const r = state.resumes.find((x) => x.id === resumeId);
    if (r?.compiledAt && r.compiledAt >= r.updatedAt) return true;
    const res = await API.compile(resumeId);
    return res.ok;
  }

  function setPendingFile(file) {
    state.pendingFile = file;
    els.cvPicked.hidden = !file;
    els.drop.hidden = !!file;
    if (!file) {
      els.cvFile.value = '';
      return;
    }
    els.cvExisting.value = '';
    els.cvPicked.innerHTML = `
      <span class="file-ic">${icon.file}</span>
      <span class="file-name"><b dir="auto">${esc(file.name)}</b><small>${fmtSize(file.size)} · new upload</small></span>
      <button type="button" class="icon-btn" data-remove-file aria-label="Remove file">${icon.close}</button>`;
  }

  // `prefill` fills a new application, e.g. from a job on the job board.
  function openForm(id = null, prefill = null) {
    const a = id ? appById(id) : prefill;
    state.editingId = id ? a.id : null;
    els.form.reset();
    els.formTitle.textContent = id ? 'Edit application' : 'New application';
    const f = els.form.elements;
    f.company.value = a?.company ?? '';
    f.title.value = a?.title ?? '';
    f.companyDesc.value = a?.companyDesc ?? '';
    f.jobDesc.value = a?.jobDesc ?? '';
    f.date.value = a?.date ?? isoDaysAgo(0);
    f.method.value = a?.method ?? '';
    f.source.value = a?.source ?? '';
    f.link.value = a?.link ?? '';
    lastLookup = id ? f.link.value.trim() : '';
    setLinkHint('');
    els.statusRadios.querySelector(`input[value="${a?.status ?? 'Applied'}"]`).checked = true;
    els.form.querySelector(`input[name="rejectedWhen"][value="${a?.rejectedAfterInterview ? 'after' : 'before'}"]`).checked = true;
    showRejectedWhen();
    f.notes.value = a?.notes ?? '';
    renderCvChoices(a?.cvId);
    if (!id && prefill?.cvChoice) els.cvExisting.value = prefill.cvChoice;
    setPendingFile(null);
    els.formDialog.showModal();
    if (!id) f.company.focus();
    if (!id && prefill?.link && !prefill.companyDesc) lookupLink();
  }

  function showRejectedWhen() {
    $('#rejectedWhenField').hidden = els.form.elements.status.value !== 'Rejected';
  }

  // Paste a job link and the company description (and anything else still empty) fills in.
  let lookupTimer = null;
  let lastLookup = '';

  function setLinkHint(text, busy = false) {
    const hint = $('#linkHint');
    hint.textContent = text;
    hint.classList.toggle('busy', busy);
  }

  async function lookupLink() {
    const f = els.form.elements;
    const url = f.link.value.trim();
    if (!safeUrl(url) || url === lastLookup) return;
    lastLookup = url;
    setLinkHint('Looking up the company…', true);
    try {
      const info = await API.lookup(url);
      if (f.link.value.trim() !== url) return;
      const filled = [];
      const fill = (name, value, label) => {
        if (!value || f[name].value.trim()) return;
        f[name].value = value;
        f[name].classList.remove('just-filled');
        void f[name].offsetWidth;
        f[name].classList.add('just-filled');
        filled.push(label);
      };
      fill('companyDesc', info.companyDesc, 'the company description');
      fill('company', info.company, 'company name');
      fill('title', info.title, 'job title');
      fill('jobDesc', info.jobDesc, 'role & requirements');
      if (filled.length) setLinkHint(`Filled in ${filled.join(', ')}.`);
      else if (f.companyDesc.value.trim()) setLinkHint('');
      else setLinkHint(/linkedin\.com/i.test(url)
        ? "LinkedIn didn't share a company description for this link. You can write a short one."
        : "Couldn't find a company description on that page. You can write one.");
    } catch (err) {
      setLinkHint(`Couldn't read that link: ${err.message}`);
    }
  }

  async function onSubmit(e) {
    e.preventDefault();
    const submit = els.form.querySelector('[type="submit"]');
    const f = new FormData(els.form);
    const existing = appById(state.editingId);
    submit.disabled = true;
    try {
      const [kind, choiceId] = (f.get('cvExisting') || ':').split(':');
      let cvId = kind === 'cv' ? choiceId : null;
      const resumeId = !state.pendingFile && kind === 'resume' ? choiceId : null;
      if (state.pendingFile) cvId = (await API.uploadCv(state.pendingFile)).id;
      if (resumeId) {
        if (!(await ensureCompiled(resumeId))) {
          toast("That resume has LaTeX errors. Open it in Resumes and fix them first.", 'error');
          return;
        }
        cvId = existing?.cvId ?? null; // replaced by the resume's PDF just below
      }
      let app = await API.putApp({
        ...(existing ?? { id: uid(), createdAt: Date.now() }),
        company: f.get('company').trim(),
        title: f.get('title').trim(),
        companyDesc: f.get('companyDesc').trim(),
        jobDesc: f.get('jobDesc').trim(),
        date: f.get('date'),
        method: f.get('method').trim(),
        source: f.get('source').trim(),
        link: f.get('link').trim(),
        status: f.get('status') || 'Applied',
        rejectedAfterInterview: f.get('status') === 'Rejected' && f.get('rejectedWhen') === 'after',
        notes: f.get('notes').trim(),
        cvId,
        updatedAt: Date.now(),
      });
      if (resumeId) app = (await API.attach(resumeId, app.id)).app;
      els.formDialog.close();
      if (!existing) state.filter = 'All';
      await refresh();
      $(`.card[data-id="${app.id}"]`)?.classList.add('pop');
      toast(existing ? 'Changes saved' : `Added ${app.company}`);
    } catch (err) {
      toast(`Couldn't save: ${err.message}`, 'error');
    } finally {
      submit.disabled = false;
    }
  }

  // ---------- actions ----------
  async function setStatus(id, status) {
    const a = appById(id);
    if (!a || a.status === status) return;
    // Rejected straight from Interviewing was after an interview; it can be changed below the status.
    const next = { ...a, status, rejectedAfterInterview: status === 'Rejected' && a.status === 'Interviewing', updatedAt: Date.now() };
    try {
      await API.putApp(next);
      await refresh();
      toast(`Moved to ${statusLabel(next)}`);
    } catch (err) {
      toast(`Couldn't save: ${err.message}`, 'error');
    }
  }

  async function updateApp(id, changes, message) {
    const a = appById(id);
    if (!a) return;
    try {
      await API.putApp({ ...a, ...changes, updatedAt: Date.now() });
      await refresh();
      toast(message);
    } catch (err) {
      toast(`Couldn't save: ${err.message}`, 'error');
    }
  }

  async function deleteApp(id) {
    try {
      await API.delApp(id);
      els.detailDialog.close();
      await refresh();
      toast('Application deleted');
    } catch (err) {
      toast(`Couldn't delete: ${err.message}`, 'error');
    }
  }

  // ---------- routing ----------
  // #/  applications · #/resumes  resume list · #/resumes/<id>  LaTeX editor · #/jobs  job board
  function route() {
    const [, view, id] = location.hash.split('/');
    for (const dlg of document.querySelectorAll('dialog[open]')) dlg.close();
    const editing = view === 'resumes' && !!id;
    els.mainView.hidden = editing;
    els.editorView.hidden = !editing;
    document.body.classList.toggle('is-editing', editing);
    if (editing) return Resumes.openEditor(id);
    Resumes.leaveEditor();
    const tab = ['resumes', 'jobs'].includes(view) ? view : 'apps';
    els.appsView.hidden = tab !== 'apps';
    els.resumesView.hidden = tab !== 'resumes';
    els.jobsView.hidden = tab !== 'jobs';
    if (tab === 'jobs') Jobs.show();
    document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('active', t.dataset.tab === tab));
  }

  // ---------- wiring ----------
  function wire() {
    els.statusRadios.innerHTML = STATUSES.map((s) => `<label class="seg s-${slug(s)}"><input type="radio" name="status" value="${s}">${s}</label>`).join('');
    $('#methods').innerHTML = METHODS.map((m) => `<option value="${m}">`).join('');
    $('#sources').innerHTML = SOURCES.map((m) => `<option value="${m}">`).join('');

    $('#newBtn').addEventListener('click', () => openForm());
    els.search.addEventListener('input', () => {
      state.query = els.search.value;
      renderList();
    });
    els.filters.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-filter]');
      if (!btn) return;
      state.filter = btn.dataset.filter;
      renderFilters();
      renderList();
    });
    els.list.addEventListener('click', (e) => {
      if (e.target.closest('[data-action="new"]')) return openForm();
      const card = e.target.closest('.card');
      if (card) openDetail(card.dataset.id);
    });

    // Dialogs: close buttons and backdrop clicks.
    for (const dlg of document.querySelectorAll('dialog')) {
      dlg.addEventListener('click', (e) => {
        if (e.target === dlg || e.target.closest('[data-close]')) dlg.close();
      });
    }
    els.detailDialog.addEventListener('close', () => (state.openId = null));

    els.form.addEventListener('submit', onSubmit);
    els.form.elements.link.addEventListener('input', () => {
      clearTimeout(lookupTimer);
      lookupTimer = setTimeout(lookupLink, 600);
    });

    els.detail.addEventListener('click', (e) => {
      const id = state.openId;
      const status = e.target.closest('[data-status]');
      if (status) return setStatus(id, status.dataset.status);
      const after = e.target.closest('[data-after]');
      if (after) {
        const yes = after.dataset.after === '1';
        if (yes === !!appById(id)?.rejectedAfterInterview) return;
        return updateApp(id, { rejectedAfterInterview: yes }, yes ? 'Marked as rejected after an interview' : 'Marked as rejected before an interview');
      }
      const btn = e.target.closest('[data-action]');
      const action = btn?.dataset.action;
      if (action === 'edit') return openForm(id);
      if (action === 'tailor') return Resumes.openNewDialog({ appId: id });
      if (action === 'delete') {
        if (btn.dataset.armed) return deleteApp(id);
        btn.dataset.armed = '1';
        btn.textContent = 'Click again to delete';
        setTimeout(() => {
          if (btn.isConnected) {
            delete btn.dataset.armed;
            btn.textContent = 'Delete';
          }
        }, 3000);
      }
    });

    // Comments save when you click away from the box.
    els.detail.addEventListener('change', (e) => {
      if (!e.target.matches('[data-notes]')) return;
      const notes = e.target.value.trim();
      if (notes !== (appById(state.openId)?.notes || '')) updateApp(state.openId, { notes }, 'Comment saved');
    });
    els.statusRadios.addEventListener('change', showRejectedWhen);

    // CV upload: browse, drag & drop, remove, or reuse.
    els.cvFile.addEventListener('change', () => setPendingFile(els.cvFile.files[0] || null));
    els.cvPicked.addEventListener('click', (e) => {
      if (e.target.closest('[data-remove-file]')) setPendingFile(null);
    });
    els.cvExisting.addEventListener('change', () => {
      if (els.cvExisting.value) setPendingFile(null);
    });
    ['dragenter', 'dragover'].forEach((t) =>
      els.drop.addEventListener(t, (e) => {
        e.preventDefault();
        els.drop.classList.add('over');
      })
    );
    ['dragleave', 'drop'].forEach((t) => els.drop.addEventListener(t, () => els.drop.classList.remove('over')));
    els.drop.addEventListener('drop', (e) => {
      e.preventDefault();
      const file = e.dataTransfer.files[0];
      if (file) setPendingFile(file);
    });

    // "N" opens a new application when you're on the list and not typing somewhere.
    document.addEventListener('keydown', (e) => {
      if (e.key.toLowerCase() !== 'n' || e.metaKey || e.ctrlKey || e.altKey) return;
      if (els.appsView.hidden || els.mainView.hidden || document.querySelector('dialog[open]')) return;
      if (e.target.matches('input, textarea, select, [contenteditable]')) return;
      e.preventDefault();
      openForm();
    });

    window.addEventListener('hashchange', route);
  }

  // ---------- phone ----------
  // The Phone button only shows on the Mac (the server won't give the link to other devices).
  let phoneUrl = null;
  async function setupPhone() {
    try {
      phoneUrl = (await API.phone()).url;
    } catch {
      return;
    }
    els.phoneBtn.hidden = false;
  }

  function loadQrLib() {
    if (window.qrcode) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = 'https://cdnjs.cloudflare.com/ajax/libs/qrcode-generator/1.4.4/qrcode.min.js';
      s.onload = resolve;
      s.onerror = reject;
      document.head.append(s);
    });
  }

  async function openPhone() {
    if (!phoneUrl) {
      toast("This Mac isn't on a network right now. Connect to Wi-Fi and try again.", 'error');
      return;
    }
    els.phoneLink.value = phoneUrl;
    els.phoneQr.innerHTML = '';
    els.phoneDialog.showModal();
    try {
      await loadQrLib();
      const qr = qrcode(0, 'M');
      qr.addData(phoneUrl);
      qr.make();
      els.phoneQr.innerHTML = qr.createSvgTag({ cellSize: 5, margin: 3, scalable: true });
    } catch {
      els.phoneQr.innerHTML = '<p class="hint">Couldn\'t load the QR code. Send yourself the link below instead.</p>';
    }
  }

  // ---------- account ----------
  function showAccount(user) {
    els.accountAvatar.textContent = initial(user.name || user.email);
    els.accountAvatar.style.setProperty('--hue', hue(user.email));
    els.accountBtn.title = `Signed in as ${user.name} (${user.email})`;
    els.accountBtn.hidden = false;
    els.adminBtn.hidden = !user.isAdmin;
  }

  async function boot() {
    els.accountBtn.addEventListener('click', async () => {
      await API.logout();
      location.replace('/login');
    });
    els.phoneBtn.addEventListener('click', openPhone);
    els.phoneCopy.addEventListener('click', async () => {
      await navigator.clipboard.writeText(els.phoneLink.value);
      toast('Link copied');
    });
    setupPhone();
    wire();
    Resumes.wire();
    Jobs.wire();
    let moved = 0;
    try {
      // Never let a stuck browser database hold up the app.
      const timeout = new Promise((_, reject) => setTimeout(() => reject(new Error('timed out')), 4000));
      moved = await Promise.race([API.migrateFromBrowser(), timeout]);
    } catch (err) {
      console.error('Moving browser data failed', err);
    }
    try {
      await refresh();
    } catch {
      els.list.innerHTML = `<div class="empty small"><p>Can't reach the tracker's server. Double-click <b>start.command</b> in the project folder (or run <code>python3 server.py</code>), then reload this page.</p></div>`;
      return;
    }
    route();
    if (moved) toast(`Moved ${moved} application${moved > 1 ? 's' : ''} from the browser into your data file`);
  }

  document.addEventListener('DOMContentLoaded', boot);

  return { state, $, esc, uid, fmtDate, agoTime, hue, initial, icon, toast, refresh, appById, openForm, safeUrl };
})();
