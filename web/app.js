import { AudioEngine, permissionMessage } from "./audio.js";
import * as disk from "./storage.js";
import { newId } from "./ids.js";
import { actionLabels, modeLabels, contextView } from "./workspace-view.js";
import { wireStudentFeedback } from "./student-feedback.js";
const $ = (id) => document.getElementById(id);
let classroom,
  draft,
  record = {},
  busy = false,
  offline = false,
  pupil = null,
  pickerMode = "pupil",
  pickerOptions = [],
  activeJob = null,
  captureEpoch = 0,
  playEpoch = 0,
  segmentIndex = 0;
let announcedTurn = null;
let pausedPlayback = null;
let reviewBlocked = false; // Local audio ownership after a conflict, not draft state.
let recognitionReady = false;
let healthTimer;
let recoveringFrom = null;
let stopping = false;
let stopSerial = 0;
let processingTimer = null;
let captureRequests = 0;
async function captureFromMicrophone(purpose) {
  captureRequests++;
  try {
    return await audio.capture(purpose);
  } finally {
    captureRequests--;
  }
}
const audio = new AudioEngine((s) => {
  $("audio-status").textContent = s;
  $("picker-audio-status").textContent = s;
  $("picker-listen").setAttribute("aria-pressed", String(audio.gate));
  $("picker-listen").textContent = audio.gate
    ? "Done speaking"
    : "Speak a number";
  $("mic").setAttribute("aria-pressed", String(audio.gate));
  $("mic").textContent = audio.gate ? "Finish recording" : "Start dictation";
  $("finish").hidden = !audio.gate;
  $("resume-audio").hidden = !pausedPlayback;
});
const sr = () => $("sr-mode").checked;
try {
  $("sr-mode").checked =
    localStorage.getItem("apni-narration") === "screen-reader";
} catch {}
function notice(text = "") {
  $("notice").setAttribute("role", "status");
  $("notice").setAttribute("aria-live", sr() ? "polite" : "off");
  $("notice").textContent = text;
  if (text) audio.cue("error");
}
async function speakNotice(text) {
  notice(text);
  if (sr() || !audio.ctx || offline) return;
  if (!activeJob) captureEpoch++;
  playEpoch++;
  audio.stop();
  try {
    await audio.play(
      "/api/notice?text=" + encodeURIComponent(text.slice(0, 500)),
    );
  } catch {
    /* The visible/SR notice remains if synthesis is unavailable. */
  }
}
function node(tag, text, attrs = {}) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  return n;
}
function button(text, fn) {
  const b = node("button", text);
  b.onclick = () => run(fn);
  return b;
}
async function run(fn) {
  try {
    await fn();
  } catch (e) {
    if (e.name !== "AbortError") await speakNotice(permissionMessage(e));
  }
}
async function api(url, options = {}, isCurrent = () => true) {
  const started = stopSerial;
  let r;
  try {
    if (/^\/api\/drafts(?:\/[^/?]+(?:\/turns)?)?(?:\?|$)/.test(url))
      options = {
        ...options,
        headers: { ...options.headers, "X-Draft-View": "work" },
      };
    r = await fetch(url, options);
  } catch (e) {
    if (!isCurrent() || started !== stopSerial || e.name === "AbortError")
      throw new DOMException("Stopped", "AbortError");
    offline = true;
    if (!sr()) audio.playOffline();
    $("reconnect").hidden = false;
    throw new Error(
      "सर्वर से संपर्क नहीं है। सहेजा काम सुरक्षित है। नई रिकॉर्डिंग रोक दी गई है। फिर जोड़ें चुनें।",
    );
  }
  if (!isCurrent()) throw new DOMException("Superseded", "AbortError");
  if (!r.ok) {
    const j = await r.json().catch(() => ({ detail: r.statusText }));
    if (!isCurrent() || started !== stopSerial)
      throw new DOMException("Superseded", "AbortError");
    const e = new Error(
      typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail),
    );
    e.status = r.status;
    throw e;
  }
  const result = await r.json();
  if (!isCurrent()) throw new DOMException("Superseded", "AbortError");
  return result;
}
const json = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});
async function persist(acquire = false) {
  try {
    await (acquire ? disk.acquire : disk.save)({ ...record });
  } catch (e) {
    $("reconnect").hidden = false;
    if (e.name === "OutboxBusy") throw e;
    offline = true;
    throw new Error(
      "डिवाइस पर रिकॉर्डिंग सुरक्षित नहीं हो सकी। जगह खाली करें और फिर जोड़ें चुनें। सहेजा उत्तर सर्वर पर है।",
    );
  }
}
function modeText(mode) {
  return modeLabels[mode] || mode;
}
function lockControls() {
  for (const b of document.querySelectorAll(
    "[data-action],#edit-controls button,#repair-controls button,#more-controls button,#menu-options button,#answers button,#question-list button,#text-form button,#range-form button,#feedback-list button",
  ))
    b.disabled = busy || offline;
  $("yes").disabled = $("no").disabled =
    busy || offline || reviewBlocked || draft?.mode !== "awaiting_reply";
  $("read-done").disabled = busy || offline || reviewBlocked;
  $("mic").disabled =
    busy ||
    offline ||
    reviewBlocked ||
    !recognitionReady ||
    draft?.mode === "reading_back";
  $("picker-listen").disabled = !recognitionReady || !pickerOptions.length;
  for (const control of document.querySelectorAll("[data-requires-settled]"))
    control.disabled = busy || offline || Boolean(draft?.proposal);
  for (const control of document.querySelectorAll("[data-command]")) {
    const command = control.dataset.command;
    const needsText = ["choose_words", "inspect", "delete"].includes(command);
    const needsSaved = ["choose_sentence", "submit"].includes(command);
    if (
      (needsText && !draft?.target) ||
      (needsSaved && (!draft?.sentences.length || draft.proposal))
    )
      control.disabled = true;
  }
}
function canAutoListen() {
  return (
    recognitionReady &&
    audio.stream?.getAudioTracks()[0]?.readyState === "live" &&
    !offline &&
    !busy &&
    !activeJob &&
    !record.audio &&
    !audio.capturePromise &&
    !reviewBlocked
  );
}
function literal(n, text) {
  n.replaceChildren();
  for (const part of text.split(/([A-Za-z]+)/)) {
    if (/^[A-Za-z]+$/.test(part)) n.append(node("span", part, { lang: "en" }));
    else n.append(document.createTextNode(part));
  }
}
function render() {
  if (!draft) return;
  $("start").hidden = true;
  $("picker").hidden = true;
  $("editor").hidden = false;
  document.body.dataset.view = "editor";
  if ($("narration-control").parentElement !== $("live-settings"))
    $("live-settings").append($("narration-control"));
  $("identity").textContent =
    draft.pupil.name +
    " · कक्षा " +
    draft.pupil.class +
    " · " +
    draft.assignment.subject;
  $("assignment-title").textContent = draft.assignment.title;
  $("revision").textContent = "Saved revision " + draft.contentRevision;
  $("question-number").textContent =
    "Question " +
    (draft.question + 1) +
    " of " +
    draft.assignment.questions.length;
  $("question-text").textContent =
    draft.assignment.questions[draft.question].text;
  $("mode-label").textContent = modeText(draft.mode);
  const focusKey = document.activeElement?.dataset.focusKey;
  contextView(draft, (text, action, extra) =>
    button(text, () => act(action, extra)),
  );
  $("answers").replaceChildren();
  const answers = draft.sentences.filter((s) => s.question === draft.question);
  $("empty").hidden = answers.length > 0;
  for (const [i, s] of answers.entries()) {
    const article = node("article");
    const p = node("p");
    literal(p, s.text);
    article.append(
      node("small", "वाक्य " + (i + 1)),
      p,
      button("Edit sentence " + (i + 1), () =>
        act("select_sentence", { sentenceId: s.id }),
      ),
    );
    article.querySelector("button").dataset.focusKey = "sentence:" + s.id;
    $("answers").append(article);
  }
  const p = draft.proposal;
  $("proposal").hidden = !p;
  $("review-questions").replaceChildren();
  if (p) {
    $("proposal-title").textContent =
      {
        submit: "Your complete assignment - review before sending",
        replace: "Proposed repair - not yet saved",
        delete: "Review this deletion before confirming",
        undo: "Review this undo before confirming",
      }[p.kind] || "Your sentence - listen before approving";
    $("proposal-before").hidden = p.kind !== "replace";
    literal($("before-text"), p.before || "");
    literal($("proposal-text"), p.text || "");
    if (p.kind === "submit")
      for (const [i, q] of p.snapshot.questions.entries()) {
        const item = node("div");
        item.append(node("h3", i + 1 + ". " + q.text));
        const answer = node("p", undefined, { class: "literal" });
        literal(
          answer,
          q.sentences.map((s) => s.text).join("\n") || "Not answered yet",
        );
        item.append(answer);
        $("review-questions").append(item);
      }
  }
  $("read-done").hidden = !(sr() && draft.mode === "reading_back");
  $("yes").disabled = $("no").disabled = draft.mode !== "awaiting_reply";
  const mode = draft.mode;
  $("selected-span").hidden =
    !draft.selectedText ||
    !["replacement", "spelling", "glossary"].includes(mode);
  literal($("selected-text"), draft.selectedText || "");
  const menu = ["words", "sentences", "glossary", "spelling"].includes(mode);
  $("menu").hidden = !menu;
  $("menu-options").replaceChildren();
  $("range-form").hidden = mode !== "words";
  $("spelling-controls").hidden = mode !== "spelling";
  if (menu) {
    $("menu-title").textContent =
      modeText(mode) + " · Page " + (draft.page + 1);
    let options = [];
    if (mode === "words")
      options = draft.tokens.map((t) => ({
        text: t.number + ". " + t.token,
        fn: () => act("select_range", { first: t.number, last: t.number }),
      }));
    if (mode === "sentences")
      options = answers.map((s, i) => ({
        text: i + 1 + ". " + s.text,
        fn: () => act("select_sentence", { sentenceId: s.id }),
      }));
    if (mode === "glossary")
      options = draft.assignment.questions[draft.question].glossary.map(
        (g, i) => ({
          text: i + 1 + ". " + g.label,
          fn: () => act("glossary_pick", { number: i + 1 }),
        }),
      );
    if (mode === "spelling") {
      options = classroom.alphabets[draft.alphabet].map((g, i) => ({
        text: i + 1 + ". " + g.label,
        fn: () => act("spell_piece", { number: i + 1 }),
      }));
      literal($("spelling-buffer"), draft.pieces.join(""));
    }
    for (const [i, o] of options
      .slice(draft.page * 5, draft.page * 5 + 5)
      .entries()) {
      const control = button(o.text, o.fn);
      control.dataset.focusKey = mode + ":" + draft.page + ":" + i;
      $("menu-options").append(control);
    }
  }
  $("receipt").hidden = !draft.receipt;
  if (draft.receipt) {
    $("receipt").textContent =
      "Sent to your teacher. Receipt " +
      draft.receipt.receipt +
      " · Revision " +
      draft.receipt.contentRevision +
      ". Later edits do not change this submitted copy.";
    const link = node("a", "Open teacher inbox");
    link.href = "/teacher";
    $("receipt").append(node("br"), link);
  }
  $("mic").disabled =
    busy || offline || reviewBlocked || draft.mode === "reading_back";
  $("announcement").setAttribute("aria-live", sr() ? "polite" : "off");
  if (sr() && announcedTurn !== draft.id + ":" + draft.turnSeq) {
    $("announcement").textContent = draft.speech.map((s) => s.text).join("\n");
    announcedTurn = draft.id + ":" + draft.turnSeq;
  }
  lockControls();
  if (focusKey && document.activeElement === document.body)
    document
      .querySelector(`[data-focus-key="${CSS.escape(focusKey)}"]`)
      ?.focus();
}
function focusAfterTurn(origin, action) {
  if (
    document.activeElement !== document.body &&
    document.activeElement !== origin
  )
    return;
  if (document.activeElement === document.body && origin === document.body)
    return;
  let next;
  if (action === "readback_done" && origin === $("read-done"))
    next = $("yes").disabled ? $("proposal-title") : $("yes");
  else if (
    ["text", "replace", "submit", "spell_done", "glossary_pick"].includes(
      action,
    ) &&
    draft.mode === "reading_back"
  )
    next = sr() ? $("read-done") : $("proposal-title");
  else if (action === "select_range" && draft.mode === "replacement")
    next = $("selected-span");
  else if (!origin.isConnected || origin.disabled || origin.closest("[hidden]"))
    next = $("menu").hidden ? $("answer-title") : $("menu-title");
  (next || origin).focus();
}
async function openPickerAfterTurn() {
  const previous = record;
  record = {};
  try {
    await persist();
  } catch (e) {
    record = previous;
    throw e;
  }
  draft = null;
  await showPicker("pupil");
}
async function act(action, extra = {}, present = true) {
  const stoppedAtStart = stopSerial;
  if (busy || offline)
    throw new Error("पहले चलती क्रिया पूरी करें या कनेक्शन फिर जोड़ें।");
  if (!draft) return;
  if (
    (activeJob || record.audio) &&
    !["apply_audio", "resume"].includes(action)
  )
    throw new Error(
      "रिकॉर्डिंग की पहचान बाकी है। प्रतीक्षा करें या रोकें चुनें।",
    );
  if (record.event)
    throw new Error("एक क्रिया की रसीद बाकी है। फिर जोड़ें चुनें।");
  audio.stop();
  playEpoch++;
  pausedPlayback = null;
  const payload = {
    eventId: newId(),
    expectedVersion: draft.turnSeq,
    action,
    ...extra,
  };
  const origin = document.activeElement;
  const epoch = captureEpoch;
  busy = true;
  lockControls();
  record = { ...record, draftId: draft.id, event: payload };
  let refusal = null;
  try {
    try {
      await persist();
    } catch (e) {
      if (e.name === "OutboxBusy") record.event = null;
      throw e;
    }
    if (action === "apply_audio" && epoch !== captureEpoch) {
      record.event = null;
      await persist();
      return null;
    }
    draft = await api(
      "/api/drafts/" + draft.id + "/turns",
      json("POST", payload),
    );
    if (draft.replayed) {
      draft = await api("/api/drafts/" + draft.id);
      reviewBlocked = Boolean(draft.proposal);
    }
    if (draft.mode !== "awaiting_reply" || !draft.proposal)
      reviewBlocked = false;
    record.state = draft;
    record.event = null;
    await persist();
    if (stoppedAtStart === stopSerial) notice();
  } catch (e) {
    if (e.status === 422) {
      record.event = null;
      await persist();
      draft = await api("/api/drafts/" + record.draftId);
      refusal = e.message;
    } else if (e.status === 409) {
      record.event = null;
      await persist();
      draft = await api("/api/drafts/" + record.draftId);
      reviewBlocked = true;
      if (stoppedAtStart === stopSerial)
        notice(e.message + " फिर सुनें चुनें।");
    }
    if (!refusal) {
      if (record.event) $("reconnect").hidden = false;
      throw e;
    }
  } finally {
    busy = false;
    if (draft) {
      render();
      if (stoppedAtStart === stopSerial) focusAfterTurn(origin, action);
    }
  }
  if (stoppedAtStart !== stopSerial) return draft;
  if (refusal) {
    await act("reprompt", { reason: refusal }, present);
    return null;
  }
  if (draft.navigation === "picker" && present) {
    await openPickerAfterTurn();
    return null;
  }
  if (present) await presentState();
  return draft;
}
async function presentState(fromSegment = 0) {
  if (!draft || sr()) return;
  const stoppedAtStart = stopSerial;
  const epoch = ++playEpoch;
  segmentIndex = fromSegment;
  pausedPlayback = null;
  try {
    for (; segmentIndex < draft.speech.length; segmentIndex++) {
      const segment = draft.speech[segmentIndex];
      $("audio-status").textContent = "ऐप पढ़ रहा है। माइक बंद है।";
      await audio.play("/api/read/" + draft.id + "/" + segment.id);
      if (epoch !== playEpoch) return;
    }
    await audio.guard();
    if (epoch !== playEpoch) return;
    if (draft.mode === "reading_back") {
      const p = draft.proposal;
      await act(
        "readback_done",
        { proposalId: p.id, promptNonce: p.promptNonce },
        false,
      );
    }
    if (stoppedAtStart !== stopSerial) return;
    if (
      draft.capturePurpose &&
      !draft.replyPaused &&
      !(draft.mode === "idle" && draft.receipt) &&
      canAutoListen()
    )
      run(listen);
    else
      $("audio-status").textContent = "माइक बंद है। बोलने के लिए माइक खोलें।";
  } catch (e) {
    if (e.name !== "AbortError") notice(e.message);
  }
}
async function choosePupil(p) {
  pupil = p;
  await showPicker("assignment");
}
async function chooseAssignment(a) {
  if (record.audio || record.event || activeJob)
    throw new Error("पहले पिछला काम खोलें। रिकॉर्डिंग या क्रिया अभी बाकी है।");
  const epoch = ++captureEpoch;
  audio.stop();
  const chosen = await api(
    "/api/drafts",
    json("POST", { pupilId: pupil.id, assignmentId: a.id }),
    () => epoch === captureEpoch,
  );
  if (epoch !== captureEpoch) return;
  record = { draftId: chosen.id, state: chosen };
  await persist(true);
  if (epoch !== captureEpoch) return;
  draft = chosen;
  render();
  $("assignment-title").focus();
  await act("resume");
}
async function showPicker(mode, requestPermission = false) {
  if (record.audio || record.event || activeJob)
    throw new Error("पहले पिछला काम खोलें। रिकॉर्डिंग या क्रिया अभी बाकी है।");
  const epoch = ++captureEpoch;
  audio.stop();
  // Permission may wait indefinitely. Render usable choices independently,
  // then coordinate it with the completed narration before opening capture.
  const microphone =
    requestPermission && !sr() && recognitionReady
      ? audio.permission().then(
          () => null,
          (error) => error,
        )
      : null;
  // Retire the previous menu before awaiting the new one. Its first button
  // must not remain actionable as if it belonged to the incoming menu.
  $("choices").replaceChildren();
  $("picker-empty").hidden = false;
  $("picker-empty").textContent = "सूची तैयार हो रही है…";
  const current = await api(
    "/api/classroom" +
      (mode === "assignment" ? "?pupil=" + encodeURIComponent(pupil.id) : ""),
    {},
    () => epoch === captureEpoch,
  );
  if (epoch !== captureEpoch) return;
  classroom = current;
  pickerMode = mode;
  $("start").hidden = true;
  $("editor").hidden = true;
  $("picker").hidden = false;
  document.body.dataset.view = "picker";
  if ($("narration-control").parentElement !== $("live-settings"))
    $("live-settings").append($("narration-control"));
  $("picker-title").textContent =
    mode === "pupil" ? "Choose your name" : "Choose an assignment";
  $("choices").replaceChildren();
  const options =
    mode === "pupil"
      ? classroom.pupils
      : classroom.assignments.filter((a) => a.pupils.includes(pupil.id));
  pickerOptions = options;
  const empty =
    mode === "pupil"
      ? "अभी कोई विद्यार्थी नहीं है।"
      : "अभी इस विद्यार्थी को कोई काम नहीं दिया गया है।";
  $("picker-empty").hidden = Boolean(options.length);
  $("picker-empty").textContent = empty;
  lockControls();
  $("picker-title").focus();
  const label = (o) => o.name || o.title + " · संस्करण " + o.version;
  options.forEach((o, i) =>
    $("choices").append(
      button(i + 1 + ". " + label(o), () =>
        mode === "pupil" ? choosePupil(o) : chooseAssignment(o),
      ),
    ),
  );
  if (!sr()) {
    audio.status("सूची पढ़ी जा रही है। माइक बंद है।");
    await audio.play(
      "/api/picker/read?ids=" +
        encodeURIComponent(options.map((o) => o.id).join(",")) +
        (mode === "assignment" ? "&pupil=" + encodeURIComponent(pupil.id) : ""),
    );
    await audio.guard();
    const permissionError = microphone ? await microphone : null;
    if (epoch !== captureEpoch || sr()) return;
    if (permissionError) {
      $("permission-retry").hidden = false;
      await speakNotice(permissionMessage(permissionError));
      return;
    }
    if (
      options.length &&
      epoch === captureEpoch &&
      !$("picker").hidden &&
      canAutoListen()
    )
      run(listenPicker);
  } else {
    $("announcement").setAttribute("aria-live", "polite");
    $("announcement").textContent =
      $("picker-title").textContent +
      " । " +
      (options.length
        ? options.map((o, i) => i + 1 + ". " + label(o)).join(" । ")
        : empty);
  }
}
async function listenPicker() {
  if (audio.capturePromise) {
    audio.end();
    return;
  }
  const epoch = ++captureEpoch,
    mode = pickerMode;
  const blob = await captureFromMicrophone("menu_reply");
  if (!blob || epoch !== captureEpoch || $("picker").hidden) return;
  const result = await api(
    "/api/picker/audio",
    { method: "POST", body: blob },
    () => epoch === captureEpoch && mode === pickerMode && !$("picker").hidden,
  );
  if (epoch !== captureEpoch || mode !== pickerMode || $("picker").hidden)
    return;
  const options = pickerOptions;
  const choice = options[result.number - 1];
  if (!choice)
    throw new Error("नंबर समझ नहीं आया। सूची फिर सुनें या नंबर चुनें।");
  if (mode === "pupil") await choosePupil(choice);
  else await chooseAssignment(choice);
}
async function begin() {
  if (record.audio || record.event || activeJob)
    throw new Error("पहले पिछला काम खोलें। रिकॉर्डिंग या क्रिया अभी बाकी है।");
  try {
    audio.unlock();
    audio.preloadOffline().catch(() => {});
  } catch (e) {
    if (!audio.ctx) $("sr-mode").checked = true;
    notice(permissionMessage(e));
  }
  await showPicker("pupil", true);
}
async function processAudio(item, recovering = false) {
  const epoch = captureEpoch;
  activeJob = item.jobId;
  const timer = setInterval(() => {
    if (epoch === captureEpoch && activeJob === item.jobId)
      audio.cue("processing");
  }, 3000);
  processingTimer = timer;
  try {
    if (item.cancelled) {
      await api("/api/drafts/" + item.draftId + "/audio/" + item.jobId, {
        method: "DELETE",
      });
      record.audio = null;
      await persist();
      return;
    }
    let job;
    try {
      job = await api("/api/drafts/" + item.draftId + "/audio/" + item.jobId);
    } catch (e) {
      if (e.status !== 409) throw e;
    }
    if (epoch !== captureEpoch) return;
    if (!job || job.status === "interrupted")
      job = await api("/api/drafts/" + item.draftId + "/audio/" + item.jobId, {
        method: "PUT",
        headers: {
          "Content-Type": "audio/wav",
          "X-Purpose": item.binding.purpose,
          "X-Nonce": item.binding.nonce,
          "X-Turn-Seq": String(item.binding.baseTurnSeq),
        },
        body: item.blob,
      });
    for (
      let i = 0;
      ["queued", "running"].includes(job.status) && i < 160;
      i++
    ) {
      await new Promise((r) => setTimeout(r, 1000));
      if (epoch !== captureEpoch) return;
      job = await api("/api/drafts/" + item.draftId + "/audio/" + item.jobId);
    }
    if (epoch !== captureEpoch) return;
    if (job.status === "interrupted")
      throw new Error(
        "पहचान सेवा से संपर्क नहीं हुआ। रिकॉर्डिंग सुरक्षित है। फिर जोड़ें चुनें।",
      );
    if (job.status !== "ready")
      throw Object.assign(
        new Error(
          job.status === "failed"
            ? "आवाज़ समझ नहीं आई। फिर प्रयास करें।"
            : "रिकॉर्डिंग अधूरी है। फिर जोड़ें या रोकें चुनें।",
        ),
        { terminal: ["failed", "cancelled"].includes(job.status) },
      );
    let result;
    if (!job.applied)
      result = await act(
        "apply_audio",
        { jobId: item.jobId, recovered: recovering },
        false,
      );
    if (epoch !== captureEpoch) return;
    record.audio = null;
    await persist();
    if (epoch !== captureEpoch) return;
    activeJob = null;
    clearInterval(timer);
    if (!recovering && result?.navigation === "picker")
      await openPickerAfterTurn();
    else if (!recovering) await presentState();
  } catch (e) {
    if (epoch !== captureEpoch) return;
    if (!offline && (e.terminal || [409, 413, 422].includes(e.status))) {
      record.audio = { ...item, cancelled: true };
      await persist();
      if (epoch !== captureEpoch) return;
      await api("/api/drafts/" + item.draftId + "/audio/" + item.jobId, {
        method: "DELETE",
      });
      if (epoch !== captureEpoch) return;
      record.audio = null;
      activeJob = null;
      clearInterval(timer);
      await persist();
      if (epoch !== captureEpoch) return;
      audio.status("रिकॉर्डिंग पूरी नहीं हुई। फिर प्रयास करें।");
      await act(
        e.status === 409 ? "reprompt" : "input_failed",
        e.status === 409
          ? { reason: "रिकॉर्डिंग का संदर्भ बदल गया। नया पाठ फिर सुनें।" }
          : {},
        !recovering,
      );
    } else {
      $("reconnect").hidden = false;
      throw e;
    }
  } finally {
    clearInterval(timer);
    if (processingTimer === timer) processingTimer = null;
    if (epoch === captureEpoch) activeJob = null;
  }
}
async function listen() {
  const stoppedAtStart = stopSerial;
  if (reviewBlocked)
    throw new Error(
      "दूसरे पन्ने का बदलाव है। दोबारा पढ़ो या फिर जोड़ें चुनें।",
    );
  if (audio.capturePromise) {
    audio.end();
    return;
  }
  if (offline || busy || activeJob)
    throw new Error("पहले चलती रिकॉर्डिंग पूरी करें।");
  if (record.audio) {
    $("reconnect").hidden = false;
    throw new Error("रिकॉर्डिंग की पहचान बाकी है। फिर जोड़ें या रोकें चुनें।");
  }
  if (!draft) return;
  if (draft.mode === "reading_back")
    throw new Error(
      "पहले पूरी आवाज़ सुनें। स्क्रीन रीडर मोड में पढ़ लिया चुनें।",
    );
  const epoch = ++captureEpoch;
  const purpose = draft.capturePurpose;
  if (!purpose) throw new Error("पहले प्रस्ताव का पूरा पाठ सुनें।");
  const binding = { purpose, nonce: draft.nonce, baseTurnSeq: draft.turnSeq };
  const blob = await captureFromMicrophone(purpose);
  if (epoch !== captureEpoch) return;
  if (!blob) {
    if (purpose === "confirmation") {
      const p = draft.proposal;
      await act(
        "confirm",
        { proposalId: p.id, replyNonce: p.replyNonce, yes: null },
        false,
      );
      if (!sr() && stoppedAtStart === stopSerial) {
        await presentState();
        return;
      }
    }
    $("audio-status").textContent =
      "आवाज़ नहीं मिली। माइक बंद है। फिर बोलने के लिए माइक खोलें।";
    await speakNotice(
      "आवाज़ नहीं मिली। माइक बंद है। फिर बोलने के लिए माइक खोलें।",
    );
    return;
  }
  const item = { draftId: draft.id, jobId: newId(), binding, blob };
  record.audio = item;
  try {
    await persist();
  } catch (e) {
    if (e.name === "OutboxBusy" && record.audio === item) record.audio = null;
    throw e;
  }
  if (epoch !== captureEpoch) return;
  $("audio-status").textContent =
    "रिकॉर्डिंग डिवाइस पर सुरक्षित है। पहचान चल रही है…";
  await processAudio(item);
}
async function stop() {
  stopSerial++;
  clearInterval(processingTimer);
  processingTimer = null;
  pausedPlayback =
    draft?.mode === "reading_back" && segmentIndex < draft.speech.length
      ? { draftId: draft.id, turnSeq: draft.turnSeq, index: segmentIndex }
      : null;
  captureEpoch++;
  playEpoch++;
  audio.stop();
  audio.status("रोक दिया। माइक बंद है।");
  const jobId = activeJob || record.audio?.jobId;
  activeJob = null;
  if (jobId && draft && !stopping) {
    stopping = true;
    try {
      record.audio = { draftId: draft.id, jobId, cancelled: true };
      await persist();
      try {
        await api("/api/drafts/" + draft.id + "/audio/" + jobId, {
          method: "DELETE",
        });
      } catch (e) {
        if (e.status !== 409) throw e;
      }
      record.audio = null;
      await persist();
    } finally {
      stopping = false;
    }
  }
  notice();
}
async function reply(yes) {
  if (reviewBlocked) throw new Error("पहले नया प्रस्ताव फिर सुनें।");
  if (draft.mode !== "awaiting_reply") return;
  const p = draft.proposal;
  await act("confirm", { proposalId: p.id, replyNonce: p.replyNonce, yes });
}
async function recover() {
  const stoppedAtStart = stopSerial;
  if (recoveringFrom === stoppedAtStart || busy || activeJob || stopping)
    return;
  recoveringFrom = stoppedAtStart;
  try {
    try {
      audio.unlock();
      audio.preloadOffline().catch(() => {});
    } catch {
      $("sr-mode").checked = true;
    }
    offline = false;
    const saved = await disk.claim();
    if (stoppedAtStart !== stopSerial) return;
    record = saved;
    if (!record.draftId) {
      $("reconnect").hidden = true;
      await begin();
      return;
    }
    const current = await api("/api/drafts/" + record.draftId);
    if (stoppedAtStart !== stopSerial) return;
    draft = current;
    reviewBlocked = Boolean(draft.proposal);
    render();
    $("assignment-title").focus();
    if (record.event) {
      const isAudio = record.event.action === "apply_audio";
      try {
        // A lost speech ACK may have saved already. Only recover that ACK
        // here. A missing event is safe to retry as content after rebinding.
        await api(
          "/api/drafts/" +
            draft.id +
            "/turns" +
            (isAudio ? "?replayOnly=true" : ""),
          json("POST", record.event),
        );
      } catch (e) {
        if (stoppedAtStart !== stopSerial) return;
        if (![409, 422].includes(e.status)) throw e;
        if (!isAudio) notice(e.message + " नया पाठ फिर सुनें।");
      }
      if (stoppedAtStart !== stopSerial) return;
      const latest = await api("/api/drafts/" + draft.id);
      if (stoppedAtStart !== stopSerial) return;
      draft = latest;
      record.event = null;
      await persist();
    }
    if (stoppedAtStart !== stopSerial) return;
    if (
      record.audio &&
      ["confirmation", "menu_reply"].includes(record.audio.binding?.purpose)
    ) {
      // An existing apply acknowledgement was recovered above. Missing old
      // replies cannot be applied after resume, so never send them to ASR.
      const item = record.audio;
      record.audio = { ...item, cancelled: true };
      await persist();
      if (stoppedAtStart !== stopSerial) return;
      try {
        await api("/api/drafts/" + item.draftId + "/audio/" + item.jobId, {
          method: "DELETE",
        });
      } catch (error) {
        if (error.status !== 409) throw error;
      }
      if (stoppedAtStart !== stopSerial) return;
      record.audio = null;
      await persist();
    } else if (record.audio) await processAudio(record.audio, true);
    if (stoppedAtStart !== stopSerial) return;
    $("reconnect").hidden = true;
    await act("resume");
  } finally {
    if (recoveringFrom === stoppedAtStart) recoveringFrom = null;
  }
}
async function health() {
  clearTimeout(healthTimer);
  let next = 5000;
  try {
    const response = await fetch("/api/health", {
      signal: AbortSignal.timeout(5000),
    });
    if (!response.ok) throw new Error("स्वास्थ्य की स्थिति नहीं मिली");
    const h = await response.json();
    const s = h.recognition.state;
    recognitionReady = s === "ready";
    lockControls();
    $("speech-health").textContent =
      "स्थानीय पहचान: " +
      {
        ready: "तैयार",
        preparing: "मॉडल तैयार हो रहा है",
        error: "उपलब्ध नहीं",
      }[s] +
      " · पढ़ने की आवाज़: " +
      (h.synthesis.state === "ready" ? "तैयार" : "उपलब्ध नहीं") +
      (h.recognition.model ? " · " + h.recognition.model : "") +
      (h.recognition.detail ? " · " + h.recognition.detail : "");
    $("speech-retry").hidden = s !== "error" && h.synthesis.state !== "error";
    if (s === "ready" && h.synthesis.state === "ready") next = 15000;
  } catch {
    recognitionReady = false;
    lockControls();
    $("speech-health").textContent = "आवाज़ की स्थिति उपलब्ध नहीं है।";
    $("speech-retry").hidden = false;
  } finally {
    clearTimeout(healthTimer);
    healthTimer = setTimeout(health, next);
  }
}
function setup() {
  const controls = [
    "choose_words",
    "choose_sentence",
    "inspect",
    "glossary",
    "spell",
    "delete",
    "undo",
    "repeat",
    "cancel",
    "help",
    "submit",
  ];
  for (const c of classroom.menus.commands) {
    if (controls.includes(c.action)) {
      const control = button(actionLabels[c.action] || c.label, () =>
        act(c.action),
      );
      control.dataset.command = c.action;
      control.title = "Hindi command: कलम, " + c.label;
      const container = ["glossary", "spell"].includes(c.action)
        ? "repair-controls"
        : ["choose_sentence", "delete", "undo"].includes(c.action)
          ? "more-controls"
          : "edit-controls";
      $(container).append(control);
    }
    $("help").append(node("p", "कलम, " + c.label));
  }
  for (const b of document.querySelectorAll("[data-action]")) {
    const command = classroom.menus.commands.find(
      (c) => c.action === b.dataset.action,
    );
    if (command) {
      b.textContent = actionLabels[b.dataset.action] || command.label;
      b.title = "Hindi command: कलम, " + command.label;
    }
    b.onclick = () => run(() => act(b.dataset.action));
  }
  $("begin").onclick = () => run(begin);
  $("restore").onclick = () => run(recover);
  $("reconnect").onclick = () => run(recover);
  $("english").onclick = () => {
    $("intro-en").hidden = !$("intro-en").hidden;
    $("english").textContent = $("intro-en").hidden
      ? "How voice commands work"
      : "Hide instructions";
    if (!$("intro-en").hidden)
      notice(
        "Use Start, choose your pupil and task. Open the microphone to speak. Hear the exact read-back, then approve or correct it. All command buttons have keyboard equivalents.",
      );
    else notice();
  };
  $("sr-mode").onchange = () => {
    try {
      localStorage.setItem("apni-narration", sr() ? "screen-reader" : "app");
    } catch {}
    if (!activeJob) captureEpoch++;
    playEpoch++;
    audio.stop();
    if (draft) render();
  };
  $("mic").onclick = () => run(listen);
  $("finish").onclick = () => audio.end();
  $("stop").onclick = () => run(stop);
  $("resume-audio").onclick = () =>
    run(() =>
      pausedPlayback?.draftId === draft.id &&
      pausedPlayback?.turnSeq === draft.turnSeq
        ? presentState(pausedPlayback.index)
        : act("repeat"),
    );
  $("yes").onclick = () => run(() => reply(true));
  $("no").onclick = () => run(() => reply(false));
  $("read-done").onclick = () =>
    run(() =>
      act(
        "readback_done",
        {
          proposalId: draft.proposal.id,
          promptNonce: draft.proposal.promptNonce,
        },
        false,
      ),
    );
  $("text-form").onsubmit = (e) => {
    e.preventDefault();
    run(async () => {
      const input = $("typed-text");
      const text = input.value;
      const result = await act(
        ["replacement", "spelling"].includes(draft.mode) ? "replace" : "text",
        { text },
      );
      if (result && input.value === text) input.value = "";
    });
  };
  $("range-form").onsubmit = (e) => {
    e.preventDefault();
    run(() =>
      act("select_range", {
        first: Number($("range-first").value),
        last: Number($("range-last").value),
      }),
    );
  };
  $("permission-retry").onclick = () =>
    run(async () => {
      audio.unlock();
      await audio.permission();
      $("permission-retry").hidden = true;
      notice("माइक तैयार है।");
    });
  $("speech-retry").onclick = () =>
    run(async () => {
      await api("/api/speech/retry", { method: "POST" });
      await health();
    });
  $("picker-repeat").onclick = () => run(() => showPicker(pickerMode));
  $("picker-back").onclick = () => {
    captureEpoch++;
    audio.stop();
    $("picker").hidden = true;
    $("start").hidden = false;
    document.body.dataset.view = "start";
    $("start-settings").append($("narration-control"));
    $("begin").focus();
  };
  $("picker-listen").onclick = () => run(listenPicker);
  $("picker-stop").onclick = () => run(stop);
  wireStudentFeedback({
    state: () => ({
      draft,
      busy,
      capturing: Boolean(
        captureRequests ||
        activeJob ||
        record.audio ||
        audio.capturePromise ||
        audio.gate,
      ),
    }),
    playNote: async (note, draftId) => {
      if (sr()) {
        $("announcement").textContent = note.text;
        return;
      }
      captureEpoch++;
      playEpoch++;
      audio.stop();
      await audio.play(
        "/api/drafts/" +
          encodeURIComponent(draftId) +
          "/feedback/" +
          encodeURIComponent(note.id) +
          "/audio",
      );
    },
  });
  window.addEventListener("keydown", (e) => {
    const help = document.querySelector(".header-help");
    if (
      e.key === "?" &&
      !e.ctrlKey &&
      !e.altKey &&
      !e.metaKey &&
      !e.target.closest?.(
        "input:not([type=checkbox]):not([type=radio]),textarea,select,[contenteditable=true]",
      )
    ) {
      e.preventDefault();
      help.open = !help.open;
      help.querySelector("summary").focus();
    }
    if (e.key === "Escape") {
      help.open = false;
      run(stop);
    }
  });
  window.addEventListener("offline", async () => {
    try {
      const response = await fetch("/api/health", {
        signal: AbortSignal.timeout(2500),
      });
      if (response.ok) return;
    } catch {}
    offline = true;
    audio.stop();
    lockControls();
    $("reconnect").hidden = false;
    notice("संपर्क टूट गया। माइक बंद है। फिर जोड़ें चुनें।");
  });
}
run(async () => {
  classroom = await api("/api/classroom");
  setup();
  record = await disk.read();
  $("restore").hidden = !record.draftId;
  $("begin").disabled = false;
  await health();
});
