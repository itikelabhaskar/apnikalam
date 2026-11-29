// Hosting availability and one shared, durable browser capability. No speech mocks.
const nativeFetch = window.fetch.bind(window);
function browserIdentity(replacement = null) {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open("apni-host-session-v1", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("identity");
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const db = open.result;
      const tx = db.transaction("identity", "readwrite");
      const store = tx.objectStore("identity");
      const read = store.get("actor");
      let actor;
      read.onsuccess = () => {
        actor = replacement || read.result;
        if (!/^[a-f0-9]{64}$/.test(actor || "")) {
          actor = [...crypto.getRandomValues(new Uint8Array(32))]
            .map((n) => n.toString(16).padStart(2, "0"))
            .join("");
        }
        store.put(actor, "actor");
      };
      tx.oncomplete = () => {
        db.close();
        resolve(actor);
      };
      tx.onerror = () => {
        db.close();
        reject(tx.error);
      };
      tx.onabort = () => {
        db.close();
        reject(tx.error);
      };
    };
  });
}
const sessionReady = (async () => {
  const actor = await browserIdentity();
  const response = await nativeFetch("/api/host/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: JSON.stringify({ actor }),
  });
  if (!response.ok)
    throw new Error(
      "Online practice could not initialise. Reload to try again.",
    );
  const session = await response.json();
  if (session.actor !== actor) await browserIdentity(session.actor);
  if (!session.voiceReady) {
    document.documentElement.dataset.hosted = "pending";
    const banner = document.querySelector(".hosting-note p");
    if (banner)
      banner.textContent =
        "Voice is being connected. You can type, repair words and send a reviewed copy to the teacher view in this browser.";
    try {
      localStorage.setItem("apni-narration", "screen-reader");
    } catch {}
    const control = document.querySelector("#sr-mode");
    if (control) control.checked = true;
  }
})();
// Observe rejection immediately; callers still receive it through fetch below.
sessionReady.catch(() => {});
window.fetch = async (...args) => {
  await sessionReady;
  return nativeFetch(...args);
};
if (document.documentElement.dataset.hosted === "pending") {
  try {
    localStorage.setItem("apni-narration", "screen-reader");
  } catch {}
  const control = document.querySelector("#sr-mode");
  if (control) control.checked = true;
}
