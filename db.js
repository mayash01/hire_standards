// Tiny IndexedDB wrapper. Two stores: applications, and cvs (the uploaded files as Blobs).
const DB = (() => {
  let dbPromise;

  function open() {
    dbPromise ??= new Promise((resolve, reject) => {
      const req = indexedDB.open('cv-tracker', 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        db.createObjectStore('applications', { keyPath: 'id' });
        db.createObjectStore('cvs', { keyPath: 'id' });
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
    return dbPromise;
  }

  async function run(store, mode, fn) {
    const db = await open();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(store, mode);
      const req = fn(tx.objectStore(store));
      tx.oncomplete = () => resolve(req.result);
      tx.onerror = () => reject(tx.error);
    });
  }

  return {
    all: (store) => run(store, 'readonly', (s) => s.getAll()),
    put: (store, value) => run(store, 'readwrite', (s) => s.put(value)),
    del: (store, id) => run(store, 'readwrite', (s) => s.delete(id)),
  };
})();
