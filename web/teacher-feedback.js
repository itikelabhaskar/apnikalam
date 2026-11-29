import { newId } from "./ids.js";
const panel = document.getElementById("teacher-feedback");
const form = document.getElementById("teacher-note-form");
const input = document.getElementById("teacher-note-text");
const save = document.getElementById("teacher-note-save");
const status = document.getElementById("teacher-note-status");
const url =
  "/api/teacher/submissions/" +
  encodeURIComponent(panel.dataset.receipt) +
  "/notes";
const storageKey = "apni-note-draft:" + panel.dataset.receipt;
let pending = null,
  busy = false,
  loadEpoch = 0;
try {
  const recovered = JSON.parse(sessionStorage.getItem(storageKey));
  if (
    typeof recovered?.eventId === "string" &&
    recovered.eventId.length <= 80 &&
    typeof recovered.text === "string" &&
    recovered.text.length <= 500
  ) {
    pending = recovered;
    input.value = recovered.text;
    status.textContent =
      "Unconfirmed note draft restored. Retry checks the same operation.";
  }
} catch {}
function persist() {
  try {
    if (pending) sessionStorage.setItem(storageKey, JSON.stringify(pending));
    else sessionStorage.removeItem(storageKey);
  } catch {
    status.textContent =
      "Browser storage is unavailable. Keep this page open to retain the note draft.";
  }
}
input.oninput = () => {
  pending = input.value ? { eventId: newId(), text: input.value } : null;
  persist();
};
const discard = document.createElement("button");
discard.type = "button";
discard.textContent = "Clear note draft";
discard.onclick = () => {
  if (busy) return;
  pending = null;
  input.value = "";
  persist();
  status.textContent = "Note draft cleared. Saved notes are unchanged.";
};
save.after(discard);
async function request(options) {
  const response = await fetch(url, options);
  const result = await response.json();
  if (!response.ok)
    throw new Error(
      result.detail ||
        "Teacher notes are unavailable. Retry when the local service is ready.",
    );
  return result;
}
async function refresh() {
  const epoch = ++loadEpoch;
  const notes = await request();
  if (epoch !== loadEpoch) return;
  const list = document.getElementById("teacher-note-list");
  list.replaceChildren();
  for (const note of notes) {
    const article = document.createElement("article");
    const text = document.createElement("p");
    text.className = "literal";
    text.textContent = note.text;
    const time = document.createElement("small");
    time.textContent = new Date(note.createdAt).toLocaleString();
    article.append(text, time);
    list.append(article);
  }
  if (!notes.length) list.textContent = "No teacher notes yet.";
}
form.onsubmit = async (event) => {
  event.preventDefault();
  if (busy) return;
  const text = input.value;
  if (!text.trim()) {
    status.textContent = "Enter a note before saving.";
    input.focus();
    return;
  }
  if (pending?.text !== text) pending = { eventId: newId(), text };
  const operation = pending;
  persist();
  busy = true;
  save.disabled = discard.disabled = true;
  status.textContent = "Saving separate feedback...";
  try {
    await request({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(operation),
    });
  } catch (error) {
    status.textContent =
      error.message +
      " Saving was not confirmed. Retry to recover the same operation; your draft is retained.";
    busy = false;
    save.disabled = discard.disabled = false;
    return;
  }
  if (pending?.eventId === operation.eventId) {
    pending = null;
    if (input.value === text) input.value = "";
    persist();
  }
  status.textContent =
    "Teacher note saved. The student's approved answer is unchanged.";
  try {
    await refresh();
  } catch {
    status.textContent =
      "Teacher note saved, but the list could not refresh. Reload to view saved feedback.";
  } finally {
    busy = false;
    save.disabled = discard.disabled = false;
  }
};
save.disabled = false;
refresh().catch((error) => {
  status.textContent =
    error.message +
    (pending
      ? " Your unconfirmed note draft is retained; Retry uses the same operation."
      : "");
});
