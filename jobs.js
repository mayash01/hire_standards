// Job board: recent roles in Israel from companies' career sites, plus jobs and hiring posts you add
// from a link (LinkedIn or anywhere). Filtered by field, date and years of experience.
const Jobs = (() => {
  const { state, $, esc, hue, initial, toast, agoTime, openForm, safeUrl } = App;

  const FIELDS = ['R&D', 'Data', 'Product', 'Business', 'Sales', 'Engineering'];
  // What to search for on LinkedIn / Indeed for each field.
  const SEARCH_TERMS = { All: '', 'R&D': 'R&D', Data: 'data', Product: 'product manager', Business: 'business', Sales: 'sales', Engineering: 'engineer' };
  const STALE_MS = 6 * 3600e3; // refresh automatically when the board is older than this
  const PAGE = 50;

  const els = {
    sub: $('#jobsSub'), refresh: $('#jobsRefresh'), companiesBtn: $('#jobsCompanies'), search: $('#jobsSearch'), posted: $('#jobsPosted'), years: $('#jobsYears'),
    source: $('#jobsSource'), hearts: $('#jobsHearts'), heartsCount: $('#jobsHeartsCount'), fields: $('#jobsFields'), list: $('#jobsList'),
    addLinkForm: $('#addLinkForm'), addLinkInput: $('#addLinkInput'), liJobs: $('#liJobs'), liPosts: $('#liPosts'), indeed: $('#indeedJobs'),
    companies: $('#companiesDialog'), companiesTitle: $('#companiesTitle'), companiesList: $('#companiesList'),
    companiesSearch: $('#companiesSearch'), addCompanyForm: $('#addCompanyForm'), addCompanyInput: $('#addCompanyInput'),
    capture: $('#captureDialog'), captureForm: $('#captureForm'), captureHint: $('#captureHint'),
  };
  const board = {
    jobs: [], refreshedAt: null, companies: 0, status: { running: false, errors: [] }, loaded: false,
    field: 'All', query: '', posted: 30, maxYears: 5, source: 'all', hearted: false, limit: PAGE,
  };
  let pollTimer = null;

  async function load() {
    const d = await API.jobs();
    Object.assign(board, { jobs: d.jobs, refreshedAt: d.refreshedAt, companies: d.companies, status: d.status, loaded: true });
  }

  async function show() {
    try {
      if (!board.loaded) {
        els.list.innerHTML = `<div class="empty small"><p>Loading jobs…</p></div>`;
        await load();
      }
      if (board.status.running) poll();
      else if (!board.refreshedAt || Date.now() - board.refreshedAt > STALE_MS) await refreshNow();
    } catch (err) {
      toast(`Couldn't load the job board: ${err.message}`, 'error');
    }
    render();
  }

  // ---------- companies ----------
  const ORIGINS = { starter: 'Built in', discovered: 'Found automatically', link: 'From a job link you pasted', manual: 'Added by you' };
  let companies = [];

  async function openCompanies() {
    els.companiesSearch.value = '';
    els.companiesList.innerHTML = `<div class="empty small"><p>Loading…</p></div>`;
    els.companies.showModal();
    await loadCompanies();
  }

  async function loadCompanies() {
    try {
      companies = (await API.companies()).companies;
    } catch (err) {
      toast(`Couldn't load the companies: ${err.message}`, 'error');
    }
    renderCompanies();
  }

  function renderCompanies() {
    const q = els.companiesSearch.value.trim().toLowerCase();
    const shown = companies.filter((c) => !q || c.company.toLowerCase().includes(q) || c.site.toLowerCase().includes(q));
    els.companiesTitle.textContent = `Companies on the board (${companies.length})`;
    els.companiesList.innerHTML = shown.length
      ? shown
          .map((c) => {
            const i = companies.indexOf(c);
            const roles = `${c.jobs} role${c.jobs === 1 ? '' : 's'}`;
            return `<div class="company-row" style="--hue:${hue(c.company)}">
              <span class="avatar">${esc(initial(c.company))}</span>
              <span class="company-main"><b dir="auto">${esc(c.company)}</b><small>${esc(c.site)} · ${ORIGINS[c.origin] || c.origin}</small></span>
              ${c.jobs ? `<button class="btn sm ghost" data-show="${i}" title="Show this company's roles on the board">${roles}</button>` : `<span class="company-none">No roles</span>`}
              ${safeUrl(c.url) ? `<a class="icon-btn" href="${esc(c.url)}" target="_blank" rel="noopener" title="Open their jobs page" aria-label="Open their jobs page">↗</a>` : ''}
              ${state.user?.isAdmin ? `<button class="btn sm ghost danger" data-remove="${i}">Remove</button>` : ''}
            </div>`;
          })
          .join('')
      : `<div class="empty small"><p>${companies.length ? 'No company matches that.' : 'No companies yet.'}</p></div>`;
  }

  // A company that isn't on the board yet: a link to its careers page or to one of its job posts.
  async function addCompany(e) {
    e.preventDefault();
    const url = els.addCompanyInput.value.trim();
    const submit = els.addCompanyForm.querySelector('[type="submit"]');
    submit.disabled = true;
    submit.textContent = 'Adding…';
    try {
      const r = await API.addCompany(url);
      const roles = r.israelJobs ? `${r.israelJobs} open role${r.israelJobs > 1 ? 's' : ''} in Israel` : 'no open roles in Israel right now';
      toast(r.added ? `Added ${r.company} (${r.site}): ${roles}` : `${r.company} is already on the board`);
      els.addCompanyInput.value = '';
      if (r.added && r.israelJobs) await refreshNow();
      await loadCompanies();
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      submit.disabled = false;
      submit.textContent = 'Add company';
    }
  }

  async function onCompanyClick(e) {
    const show = e.target.closest('[data-show]');
    if (show) {
      // All of the company's roles, whenever they were posted and whatever experience they ask for.
      const c = companies[show.dataset.show];
      Object.assign(board, { query: c.company, posted: 100000, maxYears: 99, source: 'all', hearted: false, field: 'All', limit: PAGE });
      Object.assign(els.search, { value: c.company });
      els.posted.value = '100000';
      els.years.value = '99';
      els.source.value = 'all';
      els.companies.close();
      return render();
    }
    const btn = e.target.closest('[data-remove]');
    if (!btn) return;
    const c = companies[btn.dataset.remove];
    if (!btn.dataset.armed) {
      btn.dataset.armed = '1';
      btn.textContent = 'Click to confirm';
      return setTimeout(() => {
        if (btn.isConnected) {
          delete btn.dataset.armed;
          btn.textContent = 'Remove';
        }
      }, 3000);
    }
    try {
      await API.removeCompany(c.ats, c.slug);
      toast(`Removed ${c.company} from the board`);
      await Promise.all([loadCompanies(), load()]);
      render();
    } catch (err) {
      toast(`Couldn't remove it: ${err.message}`, 'error');
    }
  }

  async function refreshNow() {
    try {
      board.status = await API.refreshJobs();
      render();
      poll();
    } catch (err) {
      toast(`Couldn't refresh: ${err.message}`, 'error');
    }
  }

  function poll() {
    clearTimeout(pollTimer);
    pollTimer = setTimeout(async () => {
      try {
        board.status = await API.jobsStatus();
        if (board.status.running) {
          renderHeader();
          return poll();
        }
        const before = new Set(board.jobs.map((j) => j.id));
        await load();
        const added = board.jobs.filter((j) => !before.has(j.id)).length;
        render();
        const failed = board.status.errors.length;
        if (failed) toast(`Updated, but ${failed} compan${failed > 1 ? 'ies' : 'y'} couldn't be reached`, 'error');
        else if (!before.size) toast(`Found ${board.jobs.length} jobs`);
        else toast(added ? `Updated · ${added} new job${added > 1 ? 's' : ''}` : 'Up to date');
      } catch (err) {
        toast(`Couldn't refresh: ${err.message}`, 'error');
      }
    }, 1500);
  }

  // ---------- filtering ----------
  function appliedKeys() {
    const links = new Set(state.apps.map((a) => a.link).filter(Boolean));
    const names = new Set(state.apps.map((a) => `${a.company}|${a.title}`.toLowerCase()));
    return (j) => links.has(j.url) || names.has(`${j.company}|${j.title}`.toLowerCase());
  }

  // Jobs that don't state the years are kept, unless the title is clearly senior (Director, VP, Head of…).
  const experienceOk = (j) => board.maxYears >= 99 || (j.years != null ? j.years <= board.maxYears : !j.senior);

  // Everything except the field filter, so the field chips can show counts.
  // Jobs you've hearted ignore the date and experience filters, so they don't disappear from "Saved for later".
  function baseFiltered(isApplied) {
    const q = board.query.trim().toLowerCase();
    const since = Date.now() - board.posted * 864e5;
    return board.jobs
      .filter((j) => !isApplied(j)) // jobs you've added to your applications leave the board
      .filter((j) => (board.source === 'hidden') === !!j.hiddenAt) // jobs marked "not relevant" only show in Hidden
      .filter((j) => !board.hearted || j.heartedAt)
      .filter((j) => ['all', 'hidden'].includes(board.source) || (board.source === 'saved') === !!j.saved)
      .filter((j) => !q || [j.title, j.company, j.department, j.location].some((v) => (v || '').toLowerCase().includes(q)))
      .filter((j) => board.hearted || board.source === 'hidden' || (j.postedAt || 0) >= since)
      .filter((j) => board.hearted || board.source === 'hidden' || experienceOk(j));
  }

  // ---------- rendering ----------
  function renderHeader() {
    const s = board.status;
    const busy = s.running;
    els.refresh.disabled = busy;
    els.refresh.classList.toggle('busy', busy);
    els.refresh.querySelector('span').textContent = !busy
      ? 'Refresh'
      : s.phase === 'descriptions' ? `Reading descriptions ${s.done}/${s.total}…`
      : s.phase === 'discovering' ? `Finding companies ${s.done}/${s.total}…`
      : s.phase === 'companies' ? `Checking ${s.done} of ${s.total}…` : 'Starting…';
    if (busy && !board.jobs.length) {
      els.sub.textContent = s.phase === 'discovering'
        ? `Looking for more companies with open roles in Israel (${s.done} of ${s.total} checked)…`
        : `Getting open roles from ${s.total || board.companies} companies' career sites…`;
    } else if (board.refreshedAt) {
      els.sub.textContent = `Roles in Israel from the last 30 days, from ${board.companies} companies' career sites, LinkedIn and jobs you've added · updated ${agoTime(board.refreshedAt)}`;
    }
  }

  function renderSearchLinks() {
    const term = [SEARCH_TERMS[board.field], board.query.trim()].filter(Boolean).join(' ');
    const q = encodeURIComponent(term);
    const posts = encodeURIComponent(['hiring', term, 'Israel'].filter(Boolean).join(' '));
    const level = board.maxYears <= 5 ? '&f_E=2%2C3' : ''; // LinkedIn's Entry level + Associate
    els.liJobs.href = `https://www.linkedin.com/jobs/search/?keywords=${q}&location=Israel&geoId=101620260&f_TPR=r2592000${level}`;
    els.liPosts.href = `https://www.linkedin.com/search/results/content/?keywords=${posts}&datePosted=%22past-month%22&sortBy=%22date_posted%22`;
    els.indeed.href = `https://il.indeed.com/jobs?q=${q}&l=Israel&fromage=14`;
    els.liJobs.textContent = `LinkedIn jobs${term ? ` · ${term}` : ''} ↗`;
  }

  function render() {
    if (!board.loaded) return;
    renderHeader();
    renderSearchLinks();
    const isApplied = appliedKeys();
    const base = baseFiltered(isApplied);

    els.fields.innerHTML = ['All', ...FIELDS]
      .map((f) => {
        const n = f === 'All' ? base.length : base.filter((j) => j.fields.includes(f)).length;
        return `<button class="chip ${board.field === f ? 'active' : ''}" data-field="${esc(f)}" role="tab" aria-selected="${board.field === f}">${esc(f)}<span>${n}</span></button>`;
      })
      .join('');

    const jobs = base
      .filter((j) => board.field === 'All' || j.fields.includes(board.field))
      .sort((a, b) => board.hearted ? b.heartedAt - a.heartedAt : (b.postedAt || 0) - (a.postedAt || 0));

    els.heartsCount.textContent = board.jobs.filter((j) => j.heartedAt && !j.hiddenAt && !isApplied(j)).length;
    els.hearts.classList.toggle('active', board.hearted);
    els.hearts.setAttribute('aria-pressed', board.hearted);

    if (!board.jobs.length) {
      els.list.innerHTML = board.status.running
        ? `<div class="empty small"><p>Checking ${board.status.total} companies' career sites. This takes about half a minute the first time.</p></div>`
        : `<div class="empty small"><p>No jobs yet. Click <b>Refresh</b> to fetch open roles.</p></div>`;
      return;
    }
    if (!jobs.length) {
      els.list.innerHTML = board.source === 'hidden' && !base.length
        ? `<div class="empty small"><p>No hidden jobs. Click <b>Not relevant</b> on a job to hide it from your board.</p></div>`
        : board.hearted && !base.length
        ? `<div class="empty small"><p>No jobs saved for later yet. Tap the heart on a job to keep it here until you apply.</p></div>`
        : `<div class="empty small"><p>No jobs match these filters.</p></div>`;
      return;
    }
    els.list.innerHTML =
      jobs.slice(0, board.limit).map(jobHTML).join('') +
      (jobs.length > board.limit
        ? `<button class="btn more-btn" data-more>Show more <span class="muted">(${jobs.length - board.limit} more)</span></button>`
        : '');
  }

  // The resume tailored for this job on the board, if you've made one.
  const tailoredFor = (j) => state.resumes.filter((r) => r.jobUrl && r.jobUrl === j.url).sort((a, b) => b.updatedAt - a.updatedAt)[0];

  function jobHTML(j) {
    const tailored = tailoredFor(j);
    const meta = [
      j.company && esc(j.company),
      j.location && `<span dir="auto">${esc(j.location)}</span>`,
      j.postedAt && `${j.saved ? 'Added' : 'Posted'} ${agoTime(j.postedAt)}`,
    ]
      .filter(Boolean)
      .join('<i>·</i>');
    const years = j.years != null ? `${j.years}+ yrs experience` : 'Experience not stated';
    const link = safeUrl(j.url)
      ? j.saved || j.origin === 'LinkedIn'
        ? `<a class="btn sm" href="${esc(j.url)}" target="_blank" rel="noopener">Open on ${/linkedin\.com/.test(j.url) ? 'LinkedIn' : 'site'} ↗</a>`
        : `<a class="btn sm primary" href="${esc(j.url)}" target="_blank" rel="noopener">Apply on company site ↗</a>`
      : '';
    return `
      <article class="job" style="--hue:${hue(j.company || j.title)}">
        <span class="avatar">${esc(initial(j.company || j.title))}</span>
        <div class="job-main">
          <div class="job-title">
            <strong dir="auto">${esc(j.title)}</strong>
            ${j.isNew ? '<span class="new-badge">New</span>' : ''}
            ${j.saved || j.origin ? `<span class="origin-badge">${esc(j.origin || 'Added')}</span>` : ''}
            <button class="heart ${j.heartedAt ? 'on' : ''}" data-heart="${esc(j.id)}" aria-pressed="${!!j.heartedAt}"
                    aria-label="${j.heartedAt ? 'Remove from saved for later' : 'Save for later'}" title="${j.heartedAt ? 'Saved for later' : 'Save for later'}">
              <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 16.5s-6.5-3.9-6.5-8.3A3.6 3.6 0 0 1 10 6a3.6 3.6 0 0 1 6.5 2.2c0 4.4-6.5 8.3-6.5 8.3Z"/></svg>
            </button>
          </div>
          <div class="job-meta">${meta}</div>
          <div class="job-tags">
            ${j.fields.map((f) => `<span class="tag">${esc(f)}</span>`).join('')}
            <span class="tag tag-years ${j.years == null ? 'unknown' : ''}">${years}</span>
          </div>
        </div>
        <div class="job-actions">
          ${link}
          ${tailored
            ? `<a class="btn sm tailor" href="#/resumes/${esc(tailored.id)}">Open tailored resume</a>`
            : `<button class="btn sm tailor" data-tailor="${esc(j.id)}" title="Makes a copy of your resume for this job, with its requirements ready in the ATS check">Tailor my resume</button>`}
          <button class="btn sm ghost" data-add="${esc(j.id)}" title="Adds this job to your applications, with its description">Add to my applications</button>
          ${j.hiddenAt
            ? `<button class="btn sm ghost" data-unhide="${esc(j.id)}">Show on my board again</button>`
            : `<button class="btn sm ghost" data-hide="${esc(j.id)}" title="Hides this job from your board, also after refreshing">Not relevant</button>`}
          ${j.saved ? `<button class="btn sm ghost danger" data-remove="${esc(j.id)}">Remove</button>` : ''}
        </div>
      </article>`;
  }

  // ---------- actions ----------
  async function addToApplications(id, btn) {
    const j = board.jobs.find((x) => x.id === id);
    if (!j) return;
    const label = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Getting the job description…';
    let details = { companyDesc: '', jobDesc: '' };
    try {
      details = await API.jobDetails(id);
    } catch {
      toast("Couldn't load the job description. You can paste it into the form.", 'error');
    } finally {
      btn.disabled = false;
      btn.textContent = label;
    }
    openForm(null, {
      company: j.company,
      title: j.title,
      link: j.url,
      companyDesc: details.companyDesc,
      jobDesc: details.jobDesc,
      cvChoice: tailoredFor(j) ? `resume:${tailoredFor(j).id}` : '',
      method: j.saved || j.origin ? '' : 'Company website',
      source: j.saved || j.origin ? (j.origin?.startsWith('LinkedIn') ? 'LinkedIn' : j.origin) : 'Job board (company site)',
    });
  }

  async function tailorResume(id, btn) {
    const j = board.jobs.find((x) => x.id === id);
    if (!j) return;
    const label = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Getting the requirements…';
    let details = { jobDesc: '' };
    try {
      details = await API.jobDetails(id);
    } catch {
      toast("Couldn't load the requirements. You can paste them into the ATS check.", 'error');
    } finally {
      btn.disabled = false;
      btn.textContent = label;
    }
    Resumes.openNewDialog({ job: { title: j.title, company: j.company, url: j.url, requirements: details.jobDesc } });
  }

  async function toggleHeart(id) {
    const j = board.jobs.find((x) => x.id === id);
    if (!j) return;
    const on = !j.heartedAt;
    j.heartedAt = on ? Date.now() : null; // show it right away; undo if saving fails
    render();
    try {
      await API.heart(id, on);
      if (on) toast('Saved for later ♥');
    } catch (err) {
      j.heartedAt = on ? null : Date.now();
      render();
      toast(`Couldn't save that: ${err.message}`, 'error');
    }
  }

  async function setHidden(id, on) {
    const j = board.jobs.find((x) => x.id === id);
    if (!j) return;
    const before = j.hiddenAt;
    j.hiddenAt = on ? Date.now() : null; // take it off the list right away; put it back if saving fails
    render();
    try {
      await API.hide(id, on);
      toast(on ? "Hidden. It won't come back when the board refreshes" : 'Back on your board');
    } catch (err) {
      j.hiddenAt = before;
      render();
      toast(`Couldn't save that: ${err.message}`, 'error');
    }
  }

  async function removeSaved(id, btn) {
    if (!btn.dataset.armed) {
      btn.dataset.armed = '1';
      btn.textContent = 'Click again';
      setTimeout(() => {
        if (btn.isConnected) {
          delete btn.dataset.armed;
          btn.textContent = 'Remove';
        }
      }, 3000);
      return;
    }
    try {
      await API.deleteJob(id);
      board.jobs = board.jobs.filter((j) => j.id !== id);
      render();
      toast('Removed from your job board');
    } catch (err) {
      toast(`Couldn't remove: ${err.message}`, 'error');
    }
  }

  // ---------- adding a job from a link ----------
  let readExtra = {}; // postedAt and company description from the page, saved along with the job
  let readTimer = null;
  let lastRead = '';

  async function openAddFromLink(url) {
    els.captureForm.reset();
    readExtra = {};
    lastRead = '';
    els.captureForm.elements.url.value = url;
    els.capture.showModal();
    await readLink();
  }

  async function readLink() {
    const f = els.captureForm.elements;
    const url = f.url.value.trim();
    if (!safeUrl(url) || url === lastRead) return;
    lastRead = url;
    els.captureHint.textContent = 'Reading the job page…';
    els.captureHint.classList.add('busy');
    try {
      const r = await API.readLink(url);
      if (f.url.value.trim() !== url) return;
      for (const k of ['title', 'company', 'location', 'description']) if (r[k] && !f[k].value.trim()) f[k].value = r[k];
      if (r.url) f.url.value = lastRead = r.url; // e.g. a LinkedIn search link becomes the job's own link
      f.origin.value = r.origin?.startsWith('LinkedIn') ? r.origin : 'Company site';
      readExtra = { postedAt: r.postedAt || null, companyDesc: r.companyDesc || '' };
      els.captureHint.textContent = r.message || (r.readable ? 'Filled in from the page. Check the details and save.' : '');
      (f.title.value ? f.description : f.title).focus();
    } catch (err) {
      els.captureHint.textContent = `Couldn't read that link: ${err.message}. You can fill in the details yourself.`;
    } finally {
      els.captureHint.classList.remove('busy');
    }
  }

  async function onCaptureSubmit(e) {
    e.preventDefault();
    const andApply = e.submitter?.value === 'apply';
    const f = new FormData(els.captureForm);
    const job = {
      ...Object.fromEntries(['title', 'company', 'location', 'url', 'origin', 'description'].map((k) => [k, (f.get(k) || '').trim()])),
      ...readExtra,
    };
    try {
      const saved = await API.saveJob(job);
      board.jobs.push(saved);
      els.capture.close();
      render();
      toast(`Added “${saved.title}” to your job board`);
      if (andApply) {
        openForm(null, {
          company: job.company, title: job.title, link: job.url, jobDesc: job.description, companyDesc: job.companyDesc,
          source: job.origin.startsWith('LinkedIn') ? 'LinkedIn' : job.origin,
        });
      }
    } catch (err) {
      toast(`Couldn't save: ${err.message}`, 'error');
    }
  }

  function wire() {
    els.refresh.addEventListener('click', refreshNow);
    els.companiesBtn.addEventListener('click', openCompanies);
    els.addCompanyForm.addEventListener('submit', addCompany);
    els.companiesSearch.addEventListener('input', renderCompanies);
    els.companiesList.addEventListener('click', onCompanyClick);
    els.search.addEventListener('input', () => {
      board.query = els.search.value;
      board.limit = PAGE;
      render();
    });
    for (const [el, key, parse] of [[els.posted, 'posted', Number], [els.years, 'maxYears', Number], [els.source, 'source', String]]) {
      el.addEventListener('change', () => {
        board[key] = parse(el.value);
        board.limit = PAGE;
        render();
      });
    }
    els.hearts.addEventListener('click', () => {
      board.hearted = !board.hearted;
      board.limit = PAGE;
      render();
    });
    els.fields.addEventListener('click', (e) => {
      const chip = e.target.closest('[data-field]');
      if (!chip) return;
      board.field = chip.dataset.field;
      board.limit = PAGE;
      render();
    });
    els.list.addEventListener('click', (e) => {
      const heart = e.target.closest('[data-heart]');
      if (heart) return toggleHeart(heart.dataset.heart);
      const add = e.target.closest('[data-add]');
      if (add) return addToApplications(add.dataset.add, add);
      const tailor = e.target.closest('[data-tailor]');
      if (tailor) return tailorResume(tailor.dataset.tailor, tailor);
      const hide = e.target.closest('[data-hide], [data-unhide]');
      if (hide) return setHidden(hide.dataset.hide || hide.dataset.unhide, !!hide.dataset.hide);
      const remove = e.target.closest('[data-remove]');
      if (remove) return removeSaved(remove.dataset.remove, remove);
      if (e.target.closest('[data-more]')) {
        board.limit += PAGE;
        render();
      }
    });
    els.addLinkForm.addEventListener('submit', (e) => {
      e.preventDefault();
      const url = els.addLinkInput.value.trim();
      els.addLinkInput.value = '';
      openAddFromLink(url);
    });
    els.captureForm.elements.url.addEventListener('input', () => {
      clearTimeout(readTimer);
      readTimer = setTimeout(readLink, 600);
    });
    els.captureForm.addEventListener('submit', onCaptureSubmit);
  }

  return { wire, show, render };
})();
