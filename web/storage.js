// A single unacknowledged event and one audio blob. No optimistic reducer.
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
export async function save(value) {
  const db = await dbp;
  return new Promise((resolve, reject) => {
    const t = db.transaction("one", "readwrite");
    t.objectStore("one").put(value, "work");
    t.oncomplete = () => resolve();
    t.onerror = () => reject(t.error);
    t.onabort = () => reject(t.error);
  });
}
