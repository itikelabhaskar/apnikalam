import { newId } from "./ids.js";

// A single pending event and WAV are shared by the browser origin. The tab
// that persisted either owns updates until it finishes or explicitly recovers.
const owner = newId();
const dbp = new Promise((resolve, reject) => {
  const r = indexedDB.open("apni-kalam-v1", 1);
  r.onupgradeneeded = () => r.result.createObjectStore("one");
  r.onsuccess = () => resolve(r.result);
  r.onerror = () => reject(r.error);
});
export async function read() {
  const db = await dbp;
  return new Promise((resolve, reject) => {
    const t = db.transaction("one");
    const r = t.objectStore("one").get("work");
    r.onsuccess = () => resolve(r.result || {});
    r.onerror = () => reject(r.error);
  });
}
async function update(change) {
  const db = await dbp;
  return new Promise((resolve, reject) => {
    const t = db.transaction("one", "readwrite");
    const store = t.objectStore("one");
    const get = store.get("work");
    let next, refused;
    get.onsuccess = () => {
      try {
        next = { ...change(get.result || {}), owner };
        store.put(next, "work");
      } catch (e) {
        refused = e;
        t.abort();
      }
    };
    t.oncomplete = () => resolve(next);
    t.onerror = () => reject(t.error);
    t.onabort = () => reject(refused || t.error);
  });
}
export function save(value) {
  return update((previous) => {
    if (
      (previous.owner || previous.audio || previous.event) &&
      previous.owner !== owner
    )
      throw new DOMException(
        "इस डिवाइस के दूसरे पन्ने पर काम बाकी है। वह पन्ना खोलें या पिछला काम फिर जोड़ें।",
        "OutboxBusy",
      );
    return value;
  });
}
// Only an intentional new-work selection may acquire a clean pointer.
// Completion callbacks always use save(), including after an outbox clears.
export function acquire(value) {
  return update((previous) => {
    if (previous.audio || previous.event)
      throw new DOMException(
        "पहले पिछला काम फिर जोड़ें। रिकॉर्डिंग या क्रिया अभी बाकी है।",
        "OutboxBusy",
      );
    return value;
  });
}
export function claim() {
  return update((previous) => previous);
}
