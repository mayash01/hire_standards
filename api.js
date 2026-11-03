// Talks to server.py. Everything the app saves goes through here.
const API = (() => {
  async function req(method, path, body, { headers = {}, keepalive = false } = {}) {
    const opts = { method, keepalive, headers: { 'X-Tracker': '1', ...headers } };
    if (body instanceof Blob) {
      opts.body = body;
    } else if (body !== undefined) {
      opts.body = JSON.stringify(body);
      opts.headers['Content-Type'] = 'application/json';
    }
    const res = await fetch('/api/' + path, opts);
    if (res.status === 401) {
      location.replace('/login'); // signed out, or the session ran out
      return new Promise(() => {});
    }
    const data = res.headers.get('Content-Type')?.includes('json') ? await res.json() : null;
    if (!res.ok) throw new Error(data?.error || `${res.status} ${res.statusText}`);
    return data;
  }

  const API = {
    state: () => req('GET', 'state'),
    logout: () => req('POST', 'logout'),

    putApp: (app) => req('PUT', `apps/${app.id}`, app),
    delApp: (id) => req('DELETE', `apps/${id}`),

    uploadCv: (file) =>
      req('POST', 'cvs', file, {
        headers: { 'X-Filename': encodeURIComponent(file.name), 'Content-Type': file.type || 'application/octet-stream' },
      }),
    cvUrl: (id, download = false) => `/api/cvs/${id}${download ? '?download=1' : ''}`,

    getResume: (id) => req('GET', `resumes/${id}`),
    putResume: (r, opts) => req('PUT', `resumes/${r.id}`, r, opts),
    delResume: (id) => req('DELETE', `resumes/${id}`),
    compile: (id) => req('POST', `resumes/${id}/compile`),
    attach: (id, appId) => req('POST', `resumes/${id}/attach`, { appId }),
    pdfUrl: (id, download = false) => `/api/resumes/${id}/pdf?${download ? 'download=1' : 't=' + Date.now()}`,

    jobs: () => req('GET', 'jobs'),
    jobsStatus: () => req('GET', 'jobs/status'),
    refreshJobs: () => req('POST', 'jobs/refresh'),
    addCompany: (url) => req('POST', 'jobs/companies', { url }),
    companies: () => req('GET', 'jobs/companies'),
    removeCompany: (ats, slug) => req('POST', 'jobs/companies/remove', { ats, slug }),
    jobDetails: (id) => req('GET', `jobs/${id}/details`),
    saveJob: (job) => req('POST', 'jobs/saved', job),
    deleteJob: (id) => req('DELETE', `jobs/${id}`),
    lookup: (url) => req('POST', 'lookup', { url }),
    readLink: (url) => req('POST', 'jobs/read-link', { url }),
    phone: () => req('GET', 'phone'),
    heart: (id, on) => req(on ? 'PUT' : 'DELETE', `jobs/${id}/heart`),
    hide: (id, on) => req(on ? 'PUT' : 'DELETE', `jobs/${id}/hide`),
    atsCheck: (id, body) => req('POST', `resumes/${id}/ats`, body),

    // The first version kept data in the browser (IndexedDB). Move anything found there
    // into the server's data file once, then clear it from the browser.
    async migrateFromBrowser() {
      if (!window.indexedDB) return 0;
      if (indexedDB.databases) {
        const dbs = await indexedDB.databases();
        if (!dbs.some((d) => d.name === 'cv-tracker')) return 0;
      }
      const [apps, cvs] = await Promise.all([DB.all('applications'), DB.all('cvs')]);
      if (!apps.length) return 0;
      const newIds = new Map();
      for (const cv of cvs) {
        const saved = await API.uploadCv(new File([cv.blob], cv.name, { type: cv.type }));
        newIds.set(cv.id, saved.id);
      }
      for (const a of apps) await API.putApp({ ...a, cvId: newIds.get(a.cvId) ?? null });
      for (const a of apps) await DB.del('applications', a.id);
      for (const cv of cvs) await DB.del('cvs', cv.id);
      return apps.length;
    },
  };
  return API;
})();
