// LaTeX resumes: the list, the "new / tailored resume" dialog, and the editor with live PDF preview.
const Resumes = (() => {
  const { state, $, esc, uid, hue, initial, icon, toast, agoTime, appById, safeUrl } = App;
  const HINT = 'Starting from an existing resume makes a copy, so the original stays as it is. Coming from Overleaf? Start from the template, then paste your LaTeX over it.';

  const STARTER = String.raw`\documentclass[11pt]{article}
\usepackage[margin=0.75in]{geometry}
\usepackage[T1]{fontenc}
\usepackage{lmodern}
\usepackage{enumitem}
\usepackage{titlesec}
\usepackage{xcolor}
\usepackage[hidelinks]{hyperref}

% Makes the PDF's text read correctly by ATS software (ligatures, bullets)
\input{glyphtounicode}
\pdfgentounicode=1

\definecolor{accent}{HTML}{2F5BD3}
\pagestyle{empty}
\setlength{\parindent}{0pt}
\setlist[itemize]{leftmargin=1.2em, itemsep=2pt, topsep=4pt}
\titleformat{\section}{\large\bfseries\color{accent}}{}{0pt}{}[\vspace{-6pt}\rule{\linewidth}{0.4pt}]
\titlespacing*{\section}{0pt}{14pt}{6pt}

% \role{Job title}{Company}{Dates}{Location}
\newcommand{\role}[4]{\textbf{#1} \hfill #3\\ \textit{#2} \hfill \textit{#4}}

\begin{document}

{\LARGE\bfseries Your Name}\\[4pt]
City, Country \textbullet{}
\href{mailto:you@example.com}{you@example.com} \textbullet{}
+00 000 000 000 \textbullet{}
\href{https://linkedin.com/in/you}{linkedin.com/in/you}

\section*{Summary}
One or two lines about who you are and what you're looking for.
Rewrite this for each job so it echoes what they're asking for.

\section*{Experience}
\role{Job Title}{Company Name}{2023 -- Present}{City}
\begin{itemize}
  \item What you did, and the result it had.
  \item Another achievement, with a number if you can.
\end{itemize}

\role{Previous Title}{Previous Company}{2020 -- 2023}{City}
\begin{itemize}
  \item Something you're proud of.
  \item A skill this job asks for, shown in action.
\end{itemize}

\section*{Education}
\role{Degree, Field of Study}{University}{2016 -- 2020}{City}

\section*{Skills}
\textbf{Tools:} Tool one, Tool two, Tool three\\
\textbf{Languages:} English (fluent), Another language

\end{document}
`;

  const els = {
    list: $('#resumeList'), newBtn: $('#newResumeBtn'),
    dialog: $('#resumeDialog'), form: $('#resumeForm'), formTitle: $('#resumeFormTitle'), base: $('#resumeBase'), app: $('#resumeApp'), hint: $('#resumeHint'),
    view: $('#editorView'), name: $('#edName'), save: $('#edSave'), edApp: $('#edApp'), engine: $('#edEngine'),
    reqBtn: $('#edReqBtn'), req: $('#edReq'), reqApp: $('#edReqApp'),
    atsTitle: $('#atsTitle'), atsReq: $('#atsReq'), atsRun: $('#atsRun'), atsResult: $('#atsResult'), attach: $('#edAttach'), compile: $('#edCompile'),
    code: $('#edCode'), errors: $('#edErrors'), pdf: $('#edPdf'), placeholder: $('#edPlaceholder'),
  };

  const appLabel = (a) => `${a.company} · ${a.title}`;
  const appsByDate = () => [...state.apps].sort((a, b) => (b.date || '').localeCompare(a.date || ''));

  // ---------- list ----------
  function renderList() {
    const resumes = [...state.resumes].sort((a, b) => b.updatedAt - a.updatedAt);
    if (!resumes.length) {
      els.list.innerHTML = `
        <div class="empty">
          <div class="empty-art" aria-hidden="true"><span></span><span></span><span></span></div>
          <h3>No resumes yet</h3>
          <p>Start from a clean LaTeX template, or paste in your resume from Overleaf. Then make a tailored copy for each job.</p>
          <button class="btn primary" data-action="new">Create your main resume</button>
        </div>`;
      return;
    }
    els.list.innerHTML = resumes
      .map((r) => {
        const app = appById(r.appId);
        const company = app?.company || r.jobCompany;
        const sub = app
          ? `Tailored for <b dir="auto">${esc(app.company)}</b> · <span dir="auto">${esc(app.title)}</span>`
          : r.jobCompany
            ? `Tailoring for <b dir="auto">${esc(r.jobCompany)}</b> · <span dir="auto">${esc(r.jobTitle)}</span> · not applied yet`
            : 'Main resume (not tied to a job)';
        return `
          <div class="r-item">
            <a class="card" href="#/resumes/${r.id}" style="--hue:${company ? hue(company) : 300}">
              <span class="avatar">${company ? esc(initial(company)) : icon.tex}</span>
              <span class="card-main">
                <span class="card-head"><strong dir="auto">${esc(r.name)}</strong></span>
                <span class="card-meta">${sub}</span>
              </span>
              <span class="card-date"><span>Edited</span><small>${agoTime(r.updatedAt)}</small></span>
            </a>
            <div class="r-actions">
              <button class="btn sm ghost" data-dup="${r.id}">Duplicate</button>
              <button class="btn sm ghost danger" data-del="${r.id}">Delete</button>
            </div>
          </div>`;
      })
      .join('');
  }

  async function duplicate(id) {
    try {
      const src = await API.getResume(id);
      await API.putResume({ id: uid(), name: `${src.name} (copy)`, appId: null, engine: src.engine, source: src.source });
      await App.refresh();
      toast('Copy created');
    } catch (err) {
      toast(`Couldn't duplicate: ${err.message}`, 'error');
    }
  }

  async function remove(btn) {
    if (!btn.dataset.armed) {
      btn.dataset.armed = '1';
      btn.textContent = 'Click again';
      setTimeout(() => {
        if (btn.isConnected) {
          delete btn.dataset.armed;
          btn.textContent = 'Delete';
        }
      }, 3000);
      return;
    }
    try {
      await API.delResume(btn.dataset.del);
      await App.refresh();
      toast('Resume deleted');
    } catch (err) {
      toast(`Couldn't delete: ${err.message}`, 'error');
    }
  }

  // ---------- new / tailor dialog ----------
  let pendingJob = null; // a job-board job the new resume is being tailored for

  // `job` ({title, company, url, requirements}) comes from the job board, before you've applied.
  function openNewDialog({ appId = null, job = null } = {}) {
    pendingJob = job;
    const resumes = [...state.resumes].sort((a, b) => b.updatedAt - a.updatedAt);
    const main = resumes.find((r) => !r.appId);
    els.base.innerHTML =
      `<option value="starter">Clean starter template</option>` +
      resumes.map((r) => `<option value="${r.id}">Copy of: ${esc(r.name)}</option>`).join('');
    els.base.value = main?.id ?? resumes[0]?.id ?? 'starter';
    els.app.innerHTML =
      `<option value="">Not tied to a job</option>` + appsByDate().map((a) => `<option value="${a.id}">${esc(appLabel(a))}</option>`).join('');
    els.app.value = appId ?? '';
    const app = appById(appId);
    const company = app?.company || job?.company;
    els.formTitle.textContent = company ? `Tailor a resume for ${company}` : 'New resume';
    els.form.elements.name.value = company ? `Resume – ${company}` : resumes.length ? 'New resume' : 'Main resume';
    els.app.closest('.field').hidden = !!job;
    els.hint.textContent = job
      ? `Makes a copy of your resume with this job's requirements ready in the ATS check. When you add the job to your applications, this resume is linked to it.`
      : HINT;
    els.dialog.showModal();
    els.form.elements.name.select();
  }

  async function onCreate(e) {
    e.preventDefault();
    const f = new FormData(els.form);
    const submit = els.form.querySelector('[type="submit"]');
    submit.disabled = true;
    try {
      const base = f.get('base');
      const src = base === 'starter' ? { source: STARTER, engine: 'pdflatex' } : await API.getResume(base);
      const id = uid();
      const job = pendingJob
        ? { appId: null, requirements: pendingJob.requirements || '', jobTitle: pendingJob.title || '', jobUrl: pendingJob.url || '', jobCompany: pendingJob.company || '' }
        : { appId: f.get('appId') || null };
      await API.putResume({ id, name: f.get('name').trim(), engine: src.engine, source: src.source, ...job });
      await App.refresh();
      els.dialog.close();
      location.hash = `#/resumes/${id}`;
    } catch (err) {
      toast(`Couldn't create the resume: ${err.message}`, 'error');
    } finally {
      submit.disabled = false;
    }
  }

  // ---------- editor ----------
  let ed = null; // code editor (CodeMirror, or a plain textarea if it couldn't load)
  let current = null; // the resume open in the editor
  let saveTimer = null;
  let saving = Promise.resolve();
  let version = 0; // bumps on every edit
  let compiledVersion = -1; // the version the PDF on screen was built from
  let compiling = false;
  let errorLines = []; // CodeMirror line handles currently marked as errors
  let suggestions = []; // ATS suggestion cards in the editor
  let sugCursor = -1;

  function makeEditor(host, onChange) {
    if (window.CodeMirror) {
      const cm = CodeMirror(host, {
        mode: 'stex', lineNumbers: true, lineWrapping: true, matchBrackets: true,
        indentUnit: 2, tabSize: 2, extraKeys: { Tab: (c) => c.replaceSelection('  ') },
      });
      cm.on('change', (_, change) => change.origin !== 'setValue' && onChange());
      return {
        get: () => cm.getValue(),
        set: (v) => { cm.setValue(v); cm.clearHistory(); },
        refresh: () => cm.refresh(),
        goto: (line) => { cm.focus(); cm.setCursor({ line: line - 1, ch: 0 }); cm.scrollIntoView(null, 120); },
        markErrors(lines) {
          errorLines.forEach((h) => cm.removeLineClass(h, 'background', 'cm-err-line'));
          errorLines = lines.filter((l) => l <= cm.lineCount()).map((l) => cm.addLineClass(l - 1, 'background', 'cm-err-line'));
        },

        // ATS suggestions shown as cards under (or above) the lines they're about.
        showSuggestions(edits, render, onAction) {
          this.clearSuggestions();
          for (const edit of edits) {
            if (edit.line > cm.lineCount()) continue;
            const handle = cm.getLineHandle(edit.line - 1);
            const node = render(edit);
            const sug = { edit, handle, node };
            sug.widget = cm.addLineWidget(handle, node, { above: edit.kind === 'insert_before', noHScroll: true });
            cm.addLineClass(handle, 'wrap', `cm-sug-line p${edit.priority}`);
            node.addEventListener('click', (e) => {
              const btn = e.target.closest('[data-sug]');
              if (btn) onAction(btn.dataset.sug, sug);
            });
            suggestions.push(sug);
          }
          sugCursor = -1;
          return suggestions.length;
        },
        removeSuggestion(sug) {
          sug.widget.clear();
          suggestions = suggestions.filter((x) => x !== sug);
          if (!suggestions.some((x) => x.handle === sug.handle)) cm.removeLineClass(sug.handle, 'wrap');
        },
        clearSuggestions() {
          suggestions.forEach((x) => {
            x.widget.clear();
            cm.removeLineClass(x.handle, 'wrap');
          });
          suggestions = [];
        },
        nextSuggestion() {
          if (!suggestions.length) return;
          sugCursor = (sugCursor + 1) % suggestions.length;
          const sug = suggestions[sugCursor];
          const line = cm.getLineNumber(sug.handle);
          if (line == null) return;
          cm.scrollIntoView({ line, ch: 0 }, 160);
          sug.node.classList.remove('flash');
          void sug.node.offsetWidth;
          sug.node.classList.add('flash');
        },
        // Returns false when the line has changed since the check, so the edit no longer fits.
        applySuggestion({ edit, handle }) {
          const n = cm.getLineNumber(handle);
          if (n == null) return false;
          const line = cm.getLine(n);
          const whole = [{ line: n, ch: 0 }, { line: n, ch: line.length }];
          if (edit.kind === 'replace') {
            if (line !== edit.original) return false;
            cm.replaceRange(edit.text, ...whole);
          } else if (edit.kind === 'append') {
            // Add to the end of the list, before a trailing \\ line break.
            const [, body, tail = ''] = line.match(/^(.*?)(\s*\\\\(?:\[[^\]]*\])?\s*)?$/);
            const sep = /[,:]\s*$/.test(body) || !body.trim() ? ' ' : ', ';
            cm.replaceRange(body.replace(/\s+$/, '') + sep + edit.append + tail, ...whole);
          } else if (edit.kind === 'insert_after') {
            cm.replaceRange('\n' + edit.text, { line: n, ch: line.length });
          } else if (edit.kind === 'insert_before') {
            cm.replaceRange(edit.text + '\n', { line: n, ch: 0 });
          }
          return true;
        },
      };
    }
    const ta = Object.assign(document.createElement('textarea'), { className: 'ed-textarea', spellcheck: false });
    host.append(ta);
    ta.addEventListener('input', onChange);
    return {
      get: () => ta.value,
      set: (v) => (ta.value = v),
      refresh() {},
      goto(line) {
        const pos = ta.value.split('\n').slice(0, line - 1).join('\n').length + 1;
        ta.focus();
        ta.setSelectionRange(pos, pos);
      },
      markErrors() {},
      showSuggestions: () => null, // the plain-text fallback lists them in the ATS panel instead
      removeSuggestion() {},
      clearSuggestions() {},
      nextSuggestion() {},
    };
  }

  function setSaveStatus(text) {
    els.save.textContent = text;
  }

  function onEdit() {
    version++;
    setSaveStatus('Editing…');
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 700);
  }

  // Saves are queued so they always reach the server in order.
  function save({ keepalive = false } = {}) {
    clearTimeout(saveTimer);
    saveTimer = null;
    if (!current) return saving;
    const snapshot = { id: current.id, name: current.name, appId: current.appId, engine: current.engine, source: ed.get() };
    saving = saving
      .then(() => API.putResume(snapshot, { keepalive }))
      .then((meta) => {
        Object.assign(current, meta);
        const i = state.resumes.findIndex((r) => r.id === meta.id);
        if (i >= 0) state.resumes[i] = meta;
        setSaveStatus('Saved');
      })
      .catch((err) => {
        setSaveStatus('Not saved');
        toast(`Couldn't save: ${err.message}`, 'error');
      });
    return saving;
  }

  const flush = () => (saveTimer ? save() : saving);

  function renderEditorChrome() {
    const app = appById(current.appId);
    els.edApp.innerHTML =
      `<option value="">No job</option>` + appsByDate().map((a) => `<option value="${a.id}">${esc(appLabel(a))}</option>`).join('');
    els.edApp.value = current.appId ?? '';
    els.engine.value = current.engine;
    els.attach.hidden = !app;
    if (app) {
      const cv = state.cvs.get(app.cvId);
      const already = cv && cv.name === `${current.name}.pdf`;
      els.attach.textContent = already ? `Update CV sent to ${app.company}` : `Use as CV for ${app.company}`;
      els.attach.title = `Saves the current PDF as the CV you sent to ${app.company}`;
    }
    els.reqApp.innerHTML = app
      ? `<h4>Tailoring for</h4>
         <p class="req-app" dir="auto"><b>${esc(app.company)}</b><br>${esc(app.title)}</p>
         ${app.jobDesc && els.atsReq.value.trim() !== app.jobDesc.trim()
           ? '<button class="link" data-use-app-req>Use this job\'s requirements in the check</button>'
           : ''}`
      : current.jobCompany
      ? `<h4>Tailoring for</h4>
         <p class="req-app" dir="auto"><b>${esc(current.jobCompany)}</b><br>${esc(current.jobTitle)}</p>
         <p class="muted">Not applied yet. ${safeUrl(current.jobUrl) ? `<a href="${esc(current.jobUrl)}" target="_blank" rel="noopener">Open the job ↗</a>` : ''}</p>`
      : `<p class="muted">Tip: pick the job this resume is for in <b>For</b> above, and its requirements fill in below.</p>`;
  }

  // ---------- ATS check ----------
  let atsRan = false; // re-check automatically after each compile once you've run it
  const dismissed = new Set(); // suggestions you've dismissed for this resume
  const sugKey = (e) => `${e.kind}|${e.message}|${e.original || ''}|${e.append || ''}`;

  function suggestionNode(e) {
    const node = document.createElement('div');
    node.className = `sug p${e.priority}`;
    const preview =
      e.kind === 'replace' ? `<del>${esc(e.original.trim())}</del><ins>${esc(e.text.trim())}</ins>`
      : e.kind === 'append' ? `<ins>… , ${esc(e.append)}</ins>`
      : e.kind.startsWith('insert') ? e.text.split('\n').map((l) => `<ins>${esc(l)}</ins>`).join('')
      : '';
    node.innerHTML = `
      <div class="sug-msg"><span class="sug-badge">ATS</span><span>${esc(e.message)}</span></div>
      ${preview ? `<pre class="sug-diff">${preview}</pre>` : ''}
      <div class="sug-actions">
        ${e.kind !== 'note' ? '<button class="btn sm primary" data-sug="apply">Apply</button>' : ''}
        <button class="btn sm ghost" data-sug="dismiss">${e.kind === 'note' ? 'Got it' : 'Dismiss'}</button>
      </div>`;
    return node;
  }

  function onSuggestion(action, sug) {
    if (action === 'dismiss') {
      dismissed.add(sugKey(sug.edit));
      ed.removeSuggestion(sug);
      updateSugCount();
      return;
    }
    if (!ed.applySuggestion(sug)) {
      toast('That line has changed since the check. Click "Check again".', 'error');
      return;
    }
    ed.removeSuggestion(sug);
    updateSugCount();
    toast('Applied (⌘Z undoes it). Compiling and re-checking…');
    compile();
  }

  function updateSugCount() {
    const el = els.atsResult.querySelector('[data-sug-count]');
    if (el) el.textContent = suggestions.length ? `${suggestions.length} suggestion${suggestions.length > 1 ? 's' : ''} marked in your resume` : 'All suggestions handled';
  }

  // Saved check inputs win; otherwise start from the linked application.
  function fillAtsInputs() {
    const app = appById(current.appId);
    els.atsTitle.value = current.jobTitle || app?.title || '';
    els.atsReq.value = current.requirements || app?.jobDesc || '';
    els.atsResult.innerHTML = '';
    atsRan = !!current.requirements; // already has requirements (e.g. tailored from the job board): check after compiling
  }

  async function runAts({ quiet = false } = {}) {
    if (!current) return;
    const requirements = els.atsReq.value.trim();
    if (!requirements) {
      if (!quiet) toast('Paste the job requirements first', 'error');
      return;
    }
    els.atsRun.disabled = true;
    els.atsRun.textContent = 'Checking…';
    try {
      await save();
      const r = await API.atsCheck(current.id, { requirements, jobTitle: els.atsTitle.value.trim() });
      current.requirements = requirements;
      current.jobTitle = els.atsTitle.value.trim();
      atsRan = true;
      renderAts(r);
    } catch (err) {
      if (!quiet) toast(`Couldn't check: ${err.message}`, 'error');
    } finally {
      els.atsRun.disabled = false;
      els.atsRun.textContent = atsRan ? 'Check again' : 'Check my resume';
    }
  }

  function renderAts(r) {
    const tone = r.score >= 80 ? 'good' : r.score >= 65 ? 'ok' : r.score >= 50 ? 'warn' : 'bad';
    const chips = (list, kind) => list.map((k) => `<span class="kw kw-${kind}">${esc(k)}</span>`).join('');
    const group = (title, list, kind) => (list.length ? `<h5>${title}</h5><div class="kw-list">${chips(list, kind)}</div>` : '');
    const kw = r.keywords;
    const years = r.years.required != null ? `<p class="ats-years">Job asks for <b>${r.years.required}+ years</b> · your resume shows <b>about ${r.years.resume}</b></p>` : '';
    const edits = (r.edits || []).filter((e) => !dismissed.has(sugKey(e)));
    const shown = ed.showSuggestions(edits, suggestionNode, onSuggestion);
    const inline =
      shown == null
        ? edits.length
          ? `<h5>Suggested changes</h5><ol class="ats-tips">${edits.map((e) => `<li class="p${e.priority}">Line ${e.line}: ${esc(e.message)}</li>`).join('')}</ol>`
          : ''
        : shown
          ? `<div class="ats-inline"><span>✎ <b data-sug-count></b></span><button class="link" data-next-sug>Show next ↓</button></div>`
          : '';
    els.atsResult.innerHTML = `
      <div class="ats-score tone-${tone}" style="--p:${r.score}">
        <div class="ring"><b>${r.score}</b><small>/100</small></div>
        <div><strong>${esc(r.verdict)}</strong><p>An estimate of your chance of passing the ATS's first filter for this job.</p></div>
      </div>
      <div class="ats-bars">
        ${r.breakdown
          .map((b) => `<div class="bar-row"><span>${esc(b.label)}</span><span class="bar"><i style="width:${(100 * b.points) / b.max}%"></i></span><b>${b.points}/${b.max}</b></div>`)
          .join('')}
      </div>
      ${inline}
      ${years}
      ${group('Missing required keywords', kw.required.missing, 'miss')}
      ${group('Missing nice-to-haves', kw.nice.missing, 'maybe')}
      ${group('Already in your resume', [...kw.required.matched, ...kw.nice.matched], 'hit')}
      ${r.suggestions.length
        ? `<h5>How to improve</h5><ol class="ats-tips">${r.suggestions.map((s) => `<li class="p${s.priority}">${esc(s.text)}</li>`).join('')}</ol>`
        : '<p class="muted">Nothing to fix. Nice work.</p>'}`;
    updateSugCount();
  }

  function showRequirements(on) {
    els.req.hidden = !on;
    els.reqBtn.setAttribute('aria-pressed', on);
    els.reqBtn.classList.toggle('on', on);
    ed?.refresh();
  }

  function showPdf() {
    els.pdf.src = API.pdfUrl(current.id) + '#view=FitH';
    els.pdf.hidden = false;
    els.placeholder.hidden = true;
  }

  function showErrors(res) {
    const errs = res.errors || [];
    ed.markErrors(errs.map((e) => e.line).filter(Boolean));
    if (res.ok && !errs.length) {
      els.errors.hidden = true;
      return;
    }
    els.errors.hidden = false;
    els.errors.className = `ed-errors ${res.ok ? 'is-warn' : ''}`;
    els.errors.innerHTML = `
      <div class="ed-errors-head">
        <b>${res.ok ? 'Compiled, with warnings' : "Couldn't compile"}</b>
        <button class="icon-btn" data-dismiss aria-label="Dismiss">${icon.close}</button>
      </div>
      <ul>
        ${errs.map((e) => `<li>${e.line ? `<button class="link" data-line="${e.line}">Line ${e.line}</button>` : ''}<span>${esc(e.message)}</span></li>`).join('')}
      </ul>
      ${res.log ? `<details><summary>Full log</summary><pre>${esc(res.log)}</pre></details>` : ''}
      ${res.ok ? '' : '<p class="muted">The preview still shows the last version that compiled.</p>'}`;
  }

  async function compile() {
    if (!current || compiling) return;
    compiling = true;
    els.compile.classList.add('busy');
    els.compile.querySelector('span').textContent = 'Compiling…';
    const startVersion = version;
    try {
      await save();
      const res = await API.compile(current.id);
      Object.assign(current, res.resume);
      showErrors(res);
      if (res.ok) {
        compiledVersion = startVersion;
        showPdf();
        if (atsRan) runAts({ quiet: true });
      }
    } catch (err) {
      toast(`Couldn't compile: ${err.message}`, 'error');
    } finally {
      compiling = false;
      els.compile.classList.remove('busy');
      els.compile.querySelector('span').textContent = 'Compile';
    }
  }

  async function attach() {
    const app = appById(current.appId);
    if (!app) return;
    if (compiledVersion !== version) await compile();
    if (compiledVersion !== version) return toast('Fix the errors first, so the PDF matches your latest edits', 'error');
    try {
      await API.attach(current.id, app.id);
      await App.refresh();
      renderEditorChrome();
      toast(`Saved as the CV you sent to ${app.company}`);
    } catch (err) {
      toast(`Couldn't attach: ${err.message}`, 'error');
    }
  }

  async function openEditor(id) {
    if (current?.id !== id) {
      await flush();
      let resume;
      try {
        resume = await API.getResume(id);
      } catch (err) {
        toast(`Couldn't open that resume: ${err.message}`, 'error');
        location.hash = '#/resumes';
        return;
      }
      current = resume;
      ed ??= makeEditor(els.code, onEdit);
      ed.set(current.source);
      ed.markErrors([]);
      version = 0;
      compiledVersion = current.compiledAt ? 0 : -1;
      els.name.value = current.name;
      els.errors.hidden = true;
      els.pdf.hidden = true;
      els.placeholder.hidden = false;
      els.placeholder.textContent = 'Compile to see your PDF here.';
      setSaveStatus('Saved');
      fillAtsInputs();
      dismissed.clear();
      ed.clearSuggestions();
      els.atsRun.textContent = 'Check my resume';
      showRequirements(true);
      if (current.compiledAt) {
        showPdf();
        if (atsRan) runAts({ quiet: true });
      } else compile();
    }
    renderEditorChrome();
    ed.refresh();
  }

  function leaveEditor() {
    if (!current) return;
    flush();
    current = null;
  }

  // ---------- wiring ----------
  function wire() {
    els.newBtn.addEventListener('click', () => openNewDialog());
    els.list.addEventListener('click', (e) => {
      if (e.target.closest('[data-action="new"]')) return openNewDialog();
      const dup = e.target.closest('[data-dup]');
      if (dup) return duplicate(dup.dataset.dup);
      const del = e.target.closest('[data-del]');
      if (del) return remove(del);
    });
    els.form.addEventListener('submit', onCreate);

    els.name.addEventListener('input', () => {
      if (!current) return;
      current.name = els.name.value.trim() || 'Untitled resume';
      setSaveStatus('Editing…');
      clearTimeout(saveTimer);
      saveTimer = setTimeout(save, 700);
    });
    els.edApp.addEventListener('change', () => {
      current.appId = els.edApp.value || null;
      save();
      const app = appById(current.appId);
      if (app && !els.atsReq.value.trim()) {
        els.atsReq.value = app.jobDesc || '';
        els.atsTitle.value = els.atsTitle.value || app.title;
      }
      renderEditorChrome();
      showRequirements(true);
    });
    els.atsRun.addEventListener('click', () => runAts());
    els.atsResult.addEventListener('click', (e) => {
      if (e.target.closest('[data-next-sug]')) ed.nextSuggestion();
    });
    els.reqApp.addEventListener('click', (e) => {
      if (!e.target.closest('[data-use-app-req]')) return;
      const app = appById(current.appId);
      els.atsReq.value = app?.jobDesc || '';
      els.atsTitle.value = app?.title || els.atsTitle.value;
      renderEditorChrome();
      runAts();
    });
    els.engine.addEventListener('change', async () => {
      current.engine = els.engine.value;
      version++;
      await save();
      compile();
    });
    els.reqBtn.addEventListener('click', () => showRequirements(els.req.hidden));
    els.compile.addEventListener('click', compile);
    els.attach.addEventListener('click', attach);
    els.errors.addEventListener('click', (e) => {
      const line = e.target.closest('[data-line]');
      if (line) ed.goto(Number(line.dataset.line));
      if (e.target.closest('[data-dismiss]')) els.errors.hidden = true;
    });

    document.addEventListener('keydown', (e) => {
      if (els.view.hidden || !(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== 's') return;
      e.preventDefault();
      compile();
    });
    // Don't lose the last few keystrokes if the tab is closed right after typing.
    window.addEventListener('pagehide', () => saveTimer && save({ keepalive: true }));
  }

  return { wire, renderList, openNewDialog, openEditor, leaveEditor };
})();
