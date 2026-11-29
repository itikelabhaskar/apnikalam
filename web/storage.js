import { newId } from "./ids.js";

// A single pending event and WAV are shared by the browser origin. The tab
// that persisted either owns updates until it finishes or explicitly recovers.
let owner = newId();
const ownerReady = (async () => {
  try {
    owner = sessionStorage.getItem("apni-tab-owner") || owner;
  } catch {}
  if (navigator.locks?.request) {
    // A duplicate tab can inherit sessionStorage. A held Web Lock distinguishes
    // it from an ordinary reload without taking another tab's writing outbox.
    const hold = () => new Promise(() => {});
    const claim = (id) =>
      new Promise((resolve) => {
        navigator.locks
          .request("apni-tab-" + id, { ifAvailable: true }, async (lock) => {
            resolve(Boolean(lock));
            if (lock) await hold();
          })
          .catch(() => resolve(false));
      });
    if (!(await claim(owner))) {
      owner = newId();
      await claim(owner);
    }
  }
  try {
    sessionStorage.setItem("apni-tab-owner", owner);
  } catch {}
})();
export function owns(record) {
  return record?.owner === owner;
}
const dbp = new Promise((resolve, reject) => {
  const r = indexedDB.open("apni-kalam-v1", 1);
  r.onupgradeneeded = () => r.result.createObjectStore("one");
  r.onsuccess = () => resolve(r.result);
  r.onerror = () => reject(r.error);
});
export async function read() {
  await ownerReady;
  const db = await dbp;
  return new Promise((resolve, reject) => {
    const t = db.transaction("one");
    const r = t.objectStore("one").get("work");
    r.onsuccess = () => resolve(r.result || {});
    r.onerror = () => reject(r.error);
  });
}
export async function backUpMissingWork(value) {
  const db = await dbp;
  return new Promise((resolve, reject) => {
    const t = db.transaction("one", "readwrite");
    const store = t.objectStore("one");
    store.put(value, "recovery:" + value.draftId);
    store.put(value.draftId, "latest-recovery");
    t.oncomplete = resolve;
    t.onerror = () => reject(t.error);
  });
}
export async function previousRecovery() {
  const db = await dbp;
  return new Promise((resolve, reject) => {
    const t = db.transaction("one"),
      store = t.objectStore("one");
    const latest = store.get("latest-recovery");
    latest.onsuccess = () => {
      if (!latest.result) {
        resolve(null);
        return;
      }
      const r = store.get("recovery:" + latest.result);
      r.onsuccess = () => resolve(r.result || null);
      r.onerror = () => reject(r.error);
    };
    latest.onerror = () => reject(latest.error);
  });
}
async function update(change) {
  await ownerReady;
  const db = await dbp;
  return new Promise((resolve, reject) => {
    const t = db.transaction("one", "readwrite");
    const store = t.objectStore("one");
    const get = store.get("work");
    let next, refused;
    get.onsuccess = () => {
      try {
        next = { ...change(get.result || {}, store), owner };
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
        "Another tab owns this workspace. Return to that tab, or deliberately resume your previous work here.",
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
        "Resume your previous work first. A recording or change is still pending.",
        "OutboxBusy",
      );
    return value;
  });
}
export function claim() {
  return update((previous) => previous);
}
export function startAfterMissingWork(previous, replacement) {
  return update((current, store) => {
    if (
      current.owner !== previous.owner ||
      current.draftId !== previous.draftId ||
      JSON.stringify(current) !== JSON.stringify(previous)
    )
      throw new DOMException(
        "The retained work changed in another tab. Reopen it before starting new work.",
        "OutboxBusy",
      );
    // Archive the exact retained event/blob in the same transaction that changes
    // the active pointer. Nothing from it is replayed into the new workspace.
    store.put(current, "recovery:" + current.draftId);
    store.put(current.draftId, "latest-recovery");
    return replacement;
  });
}
