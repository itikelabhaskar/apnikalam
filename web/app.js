import { AudioEngine, permissionMessage } from "./audio.js";
import * as disk from "./storage.js";
import { newId } from "./ids.js";
import { actionLabels, modeLabels, contextView } from "./workspace-view.js";
import { wireStudentFeedback } from "./student-feedback.js";
import { toggleHelp, closePanels, closeSettings } from "./panels.js";
import { ui, setLanguage, loadLanguages, localize } from "./language.js";
import {
  LiveTranscription,
  restream,
  uploadFinal,
} from "./live-transcription.js";
import { setupVoiceChoices } from "./browser-voice.js";
const $ = (id) => document.getElementById(id);
let classroom,
  draft,
  record = {},
  busy = false,
  offline = false,
  activeJob = null,
  captureEpoch = 0,
  playEpoch = 0,
  segmentIndex = 0;
let announcedTurn = null;
let pausedPlayback = null;
let ownershipBlocked = false;
const ownershipChannel =
  typeof BroadcastChannel === "function"
    ? new BroadcastChannel("apni-workspace-owner")
    : null;
let reviewBlocked = false; // Local audio ownership after a conflict, not draft state.
let recognitionReady = false;
let voiceSession = false;
let dismissedReceipt = null;
let healthTimer;
let recoveringFrom = null;
let stopping = false;
let stopSerial = 0;
let processingTimer = null;
let captureRequests = 0;
let setupDone = false;
let missingWork = null;
let linkedWork = null;
const captureControllers = new Set();
const hostedStreams = new Set();
const isHostedVoice = () =>
  document.documentElement.dataset.hosted === "google";
function livePreview(text = "") {
  const output = $("live-transcript");
  if (output) {
    output.hidden = !text;
    output.textContent = text ? "Still listening: " + text : "";
  }
}
function cancelHosted() {
  for (const stream of hostedStreams) stream.close();
  hostedStreams.clear();
  livePreview();
}
async function captureFromMicrophone(purpose, context) {
  const controller = new AbortController();
  captureControllers.add(controller);
  captureRequests = captureControllers.size;
  lockControls();
  let stream;
  try {
    if (isHostedVoice()) {
      audio.status("Connecting live voice. Microphone is off.");
      stream = await LiveTranscription.open(
        context,
        livePreview,
        controller.signal,
      );
      hostedStreams.add(stream);
      if (controller.signal.aborted)
        throw new DOMException("Stopped", "AbortError");
    }
    const blob = await Promise.race([
      audio.capture(
        purpose,
        stream ? (frame, rate) => stream.push(frame, rate) : null,
      ),
      new Promise((_, reject) =>
        controller.signal.addEventListener(
          "abort",
          () => reject(new DOMException("Cancelled", "AbortError")),
          { once: true },
        ),
      ),
    ]);
    return { blob, stream };
  } catch (e) {
    stream?.close();
    hostedStreams.delete(stream);
    throw e;
  } finally {
    captureControllers.delete(controller);
    captureRequests = captureControllers.size;
    lockControls();
  }
}
const audio = new AudioEngine((s) => {
  $("audio-status").textContent = ui(s);
  $("mic").setAttribute("aria-pressed", String(audio.gate));
  $("mic").textContent = ui(
    audio.gate
      ? "Finish recording"
      : draft?.mode === "awaiting_reply"
        ? "Speak your reply"
        : ["words", "glossary", "spelling", "sentences"].includes(draft?.mode)
          ? "Speak a choice"
          : draft?.mode === "replacement"
            ? "Speak replacement"
            : "Start dictation",
  );
  $("finish").hidden = !audio.gate;
  $("resume-audio").hidden = !pausedPlayback;
  if ($("language"))
    $("language").disabled = Boolean(
      audio.gate ||
        captureRequests ||
        activeJob ||
        audio.capturePromise ||
        record.audio ||
        draft?.proposal ||
        busy,
    );
  if ($("voice-preview"))
    $("voice-preview").disabled =
      document.documentElement.dataset.hosted === "pending" ||
      Boolean(
        audio.gate || captureRequests || activeJob || record.audio || busy,
      );
  if ($("sr-mode"))
    $("sr-mode").disabled =
      document.documentElement.dataset.hosted === "pending" ||
      Boolean(audio.gate || captureRequests || activeJob || record.audio);
  lockControls();
});
const sr = () => $("sr-mode").checked;
try {
  $("sr-mode").checked =
    localStorage.getItem("apni-narration") === "screen-reader";
} catch {}
function notice(text = "") {
  $("notice").setAttribute("role", "status");
  $("notice").setAttribute("aria-live", sr() ? "polite" : "off");
  $("notice").textContent = ui(text);
  $("notice-banner").hidden = !text;
  if (text) audio.cue("error");
  if (
    text &&
    (!$("reconnect").hidden ||
      !$("speech-retry").hidden ||
      !$("permission-retry").hidden)
  )
    document.querySelector(".system-strip").open = true;
}
async function speakNotice(text) {
  text = ui(text);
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
  const b = node("button", ui(text));
  b.onclick = () => run(fn);
  return b;
}
async function run(fn) {
  try {
    await fn();
  } catch (e) {
    if (
      ["NotAllowedError", "NotFoundError", "NotReadableError"].includes(e.name)
    )
      $("permission-retry").hidden = false;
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
      "Connection lost. Your saved work is safe. New recording is paused. Choose Reconnect.",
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
      "The recording could not be stored on this device. Free some space and reconnect. Approved answers remain on the server.",
    );
  }
}
function modeText(mode) {
  return modeLabels[mode] || mode;
}
function lockControls() {
  for (const id of ["voice-output", "browser-voice-en", "browser-voice-hi"]) {
    const control = $(id);
    if (control)
      control.disabled = Boolean(
        ownershipBlocked ||
          busy ||
          captureRequests ||
          activeJob ||
          record.audio ||
          audio.capturePromise,
      );
  }
  if (document.documentElement.dataset.hosted === "pending")
    $("mic").textContent = "Voice connection pending";
  const hostedVoicePending =
    document.documentElement.dataset.hosted === "pending" &&
    !audio.usesBrowserVoice();
  if ($("readback-enabled"))
    $("readback-enabled").disabled = Boolean(
      ownershipBlocked ||
        busy ||
        offline ||
        captureRequests ||
        activeJob ||
        audio.capturePromise ||
        record.audio ||
        draft?.proposal ||
        (draft && !["idle", "sentences"].includes(draft.mode)),
    );
  $("sr-mode").disabled =
    hostedVoicePending ||
    Boolean(
      captureRequests || activeJob || audio.capturePromise || record.audio,
    );
  $("language").disabled = Boolean(
    ownershipBlocked ||
      busy ||
      offline ||
      captureRequests ||
      activeJob ||
      audio.capturePromise ||
      record.audio ||
      draft?.proposal ||
      (draft && !["idle", "sentences"].includes(draft.mode)),
  );
  $("voice-preview").disabled =
    hostedVoicePending ||
    Boolean(
      ownershipBlocked ||
        busy ||
        captureRequests ||
        activeJob ||
        record.audio ||
        audio.capturePromise,
    );
  for (const b of document.querySelectorAll(
    "[data-action],#edit-controls button,#repair-controls button,#more-controls button,#menu-options button,#answers button,#question-list button,#text-form button,#range-form button,#feedback-list button",
  ))
    b.disabled =
      ownershipBlocked ||
      busy ||
      offline ||
      Boolean(captureRequests && !b.closest("#feedback-list"));
  $("yes").disabled = $("no").disabled =
    ownershipBlocked ||
    busy ||
    offline ||
    reviewBlocked ||
    draft?.mode !== "awaiting_reply";
  $("read-done").disabled =
    ownershipBlocked || busy || offline || reviewBlocked;
  $("mic").disabled =
    ownershipBlocked ||
    busy ||
    offline ||
    reviewBlocked ||
    !recognitionReady ||
    Boolean(captureRequests && !audio.gate) ||
    draft?.mode === "reading_back";
  for (const control of document.querySelectorAll("[data-requires-settled]"))
    control.disabled =
      ownershipBlocked || busy || offline || Boolean(draft?.proposal);
  for (const control of document.querySelectorAll("[data-command]")) {
    const command = control.dataset.command;
    const needsText = ["choose_words", "inspect", "delete"].includes(command);
    const needsSaved = ["choose_sentence", "submit"].includes(command);
    if (
      (needsText && !draft?.target) ||
      (needsSaved && (!draft?.sentences.length || draft.proposal))
    )
      control.disabled = true;
    control.hidden = Boolean(
      (needsText && !draft?.target) ||
        (needsSaved && (!draft?.sentences.length || draft.proposal)) ||
        (command === "cancel" && !draft?.proposal && draft?.mode === "idle"),
    );
  }
  const undoControl = document.querySelector('[data-command="undo"]');
  if (undoControl) undoControl.hidden = !draft?.canUndo && !draft?.proposal;
}
function canAutoListen() {
  return (
    recognitionReady &&
    audio.stream?.getAudioTracks()[0]?.readyState === "live" &&
    !offline &&
    !busy &&
    !activeJob &&
    !record.audio &&
    !captureRequests &&
    !audio.capturePromise &&
    !reviewBlocked &&
    !ownershipBlocked &&
    !$("settings-panel").open &&
    voiceSession
  );
}
function literal(n, text) {
  n.replaceChildren();
  for (const part of text.split(/([A-Za-z]+)/)) {
    if (/^[A-Za-z]+$/.test(part))
      n.append(
        node("span", part, {
          lang:
            draft?.language === "hi-Latn" && !/^[A-Z]{2,}$/.test(part)
              ? "hi-Latn"
              : "en",
        }),
      );
    else n.append(document.createTextNode(part));
  }
}
function render() {
  if (!draft) return;
  setLanguage(draft.language || "en");
  $("language").value = draft.language || "hi";
  $("readback-enabled").checked = draft.readbackEnabled === true;
  $("language-summary").textContent = {
    en: "English",
    hi: "हिन्दी",
    "hi-Latn": "Roman Hindi",
  }[draft.language || "hi"];
  $("language-summary").lang = draft.language || "hi";
  $("roman-hint").hidden = draft.language !== "hi-Latn";
  $("start").hidden = true;
  $("editor").hidden = false;
  if ($("notice-banner").parentElement !== $("voice-notices"))
    $("voice-notices").append($("notice-banner"));
  document.body.dataset.view = "editor";
  $("identity").textContent = draft.anonymous
    ? ui("Your writing space")
    : draft.assignment.subject;
  $("assignment-title").textContent = draft.assignment.title;
  $("revision").textContent =
    ui("Saved revision") + " " + draft.contentRevision;
  $("question-number").textContent =
    ui("Question") +
    " " +
    (draft.question + 1) +
    " / " +
    draft.assignment.questions.length;
  $("question-text").textContent =
    draft.assignment.questions[draft.question].text;
  $("question-text").lang = draft.anonymous
    ? draft.language
    : /[\u0900-\u097f]/.test($("question-text").textContent)
      ? "hi"
      : "en";
  for (const id of [
    "answers",
    "proposal-text",
    "before-text",
    "selected-text",
    "spelling-buffer",
    "menu-options",
    "announcement",
  ])
    $(id).lang = draft.language || "hi";
  $("mode-label").textContent = ui(modeText(draft.mode));
  const step =
    draft.proposal?.kind === "submit" || draft.receipt
      ? "send"
      : draft.proposal
        ? "review"
        : "speak";
  for (const item of document.querySelectorAll("#journey li")) {
    if (item.dataset.step === step) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  }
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
    const heading = node("div", undefined, { class: "sentence-heading" });
    const remove = button("×", () =>
      act("remove_sentence", { sentenceId: s.id }),
    );
    remove.setAttribute("aria-label", ui("Remove sentence") + " " + (i + 1));
    remove.title = ui("Remove sentence") + " " + (i + 1);
    remove.className = "close-control";
    remove.dataset.focusKey = "remove:" + s.id;
    heading.append(node("small", ui("Sentence") + " " + (i + 1)), remove);
    const edit = button(ui("Edit sentence") + " " + (i + 1), () =>
      act("select_sentence", { sentenceId: s.id }),
    );
    edit.dataset.focusKey = "sentence:" + s.id;
    article.append(heading, p, edit);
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
      }[p.kind] ||
      (draft.readbackEnabled
        ? "Your sentence - listen before approving"
        : "Review this sentence before keeping it");
    $("proposal-title").textContent = ui($("proposal-title").textContent);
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
      ui(modeText(mode)) + " · " + ui("Page") + " " + (draft.page + 1);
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
        text:
          i +
          1 +
          ". " +
          (draft.language === "en" || draft.language === "hi-Latn"
            ? g.englishLabel
            : g.label),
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
  $("receipt").hidden = !draft.receipt || dismissedReceipt === draft.receipt.id;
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
    const dismiss = button("×", () => {
      dismissedReceipt = draft.receipt.id;
      $("receipt").hidden = true;
      $("answer-title").focus();
    });
    dismiss.id = "receipt-close";
    dismiss.className = "close-control banner-close";
    dismiss.setAttribute("aria-label", ui("Dismiss receipt message"));
    $("receipt").append(dismiss);
  }
  $("mic").disabled =
    busy || offline || reviewBlocked || draft.mode === "reading_back";
  $("announcement").setAttribute("aria-live", sr() ? "polite" : "off");
  $("audio-status").setAttribute("aria-live", sr() ? "polite" : "off");
  if (sr() && announcedTurn !== draft.id + ":" + draft.turnSeq) {
    $("announcement").textContent = draft.speech.map((s) => s.text).join("\n");
    announcedTurn = draft.id + ":" + draft.turnSeq;
  }
  lockControls();
  localize();
  $("help").replaceChildren();
  $("help").lang = draft.language || "hi";
  for (const command of classroom.menus.commands) {
    if (["switch"].includes(command.action)) continue;
    const alias =
      draft.language === "en"
        ? classroom.menus.englishCommands[command.action]?.[0]
        : draft.language === "hi-Latn"
          ? classroom.menus.romanCommands[command.action]
          : command.label;
    const label = alias
      ? (draft.language === "en" || draft.language === "hi-Latn"
          ? "Kalam, "
          : "कलम, ") + alias
      : "";
    for (const control of document.querySelectorAll(
      `[data-command="${command.action}"],[data-action="${command.action}"]`,
    ))
      control.title = label;
    if (label) $("help").append(node("p", label));
  }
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
  if (draft.proposal?.kind === "submit" && action !== "readback_done")
    next = $("proposal-title");
  else if (action === "readback_done" && origin === $("read-done"))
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
async function act(action, extra = {}, present = true) {
  const explicitPlayback =
    (document.documentElement.dataset.hosted !== "pending" ||
      audio.usesBrowserVoice()) &&
    ["read_question", "repeat", "help", "inspect"].includes(action);
  const stoppedAtStart = stopSerial;
  if (ownershipBlocked || busy || offline)
    throw new Error("Wait for the current action, or reconnect.");
  if (!draft) return;
  if (
    (activeJob || record.audio) &&
    !["apply_audio", "resume"].includes(action)
  )
    throw new Error(
      "Your recording is still being recognised. Wait, or choose Stop.",
    );
  if (record.event)
    throw new Error(
      "A change is waiting for its acknowledgement. Choose Reconnect.",
    );
  if (present && (!sr() || explicitPlayback)) audio.unlock();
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
    if (
      action === "resume" &&
      !ownershipBlocked &&
      !record.audio &&
      draft.proposal?.replyNonce
    )
      reviewBlocked = false;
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
        notice(e.message + " Choose Read again.");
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
  if (present)
    await presentState(
      0,
      action !== "read_question" && !sr(),
      explicitPlayback,
    );
  return draft;
}
async function presentState(
  fromSegment = 0,
  allowCapture = true,
  explicitlyRequested = false,
) {
  if (!draft || (sr() && !explicitlyRequested)) return;
  const stoppedAtStart = stopSerial;
  const epoch = ++playEpoch;
  segmentIndex = fromSegment;
  pausedPlayback = null;
  try {
    for (; segmentIndex < draft.speech.length; segmentIndex++) {
      const segment = draft.speech[segmentIndex];
      $("audio-status").textContent = ui("Reading aloud. Microphone off.");
      await audio.play("/api/read/" + draft.id + "/" + segment.id, {
        text: segment.spokenText || segment.text,
        language: segment.language,
      });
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
      allowCapture &&
      draft.capturePurpose &&
      !draft.replyPaused &&
      !(draft.mode === "idle" && draft.receipt) &&
      canAutoListen()
    )
      run(listen);
    else
      $("audio-status").textContent = ui(
        "Microphone off. Choose the microphone when you are ready to speak.",
      );
  } catch (e) {
    if (e.name !== "AbortError") {
      if (epoch !== playEpoch) return;
      audio.status(
        "Read-aloud is unavailable. Microphone off. Try Listen again or use your screen reader.",
      );
      notice(e.message);
      $("notice").setAttribute("aria-live", "polite");
      $("use-browser-voice").hidden =
        !audio.browserVoice.available || audio.usesBrowserVoice();
      $("use-reader").hidden = !draft?.proposal;
    }
  }
}
async function openWorkspace() {
  const params = new URL(location.href).searchParams;
  if (params.has("assignment") && params.has("pupil")) {
    const selected = await api(
      "/api/drafts",
      json("POST", {
        pupilId: params.get("pupil"),
        assignmentId: params.get("assignment"),
      }),
    );
    if (selected.id !== record.draftId && !record.audio && !record.event) {
      if (!record.draftId) {
        record = { draftId: selected.id, state: selected };
        await persist(true);
      } else {
        linkedWork = selected;
        draft = selected;
        ownershipBlocked = true;
        render();
        $("restore").textContent = "Open this assignment here";
        $("restore").hidden = false;
        $("recovery-bar").hidden = false;
        return;
      }
    }
  }
  if (record.draftId) {
    try {
      draft = await api("/api/drafts/" + record.draftId);
    } catch (e) {
      if (e.status !== 409) throw e;
      await disk.backUpMissingWork(record);
      missingWork = record;
      draft = record.state || null;
      ownershipBlocked = true;
      if (draft) render();
      $("recovery-bar").hidden = false;
      $("restore").textContent = "Start a new writing practice";
      $("restore").hidden = false;
      $("download-recovery").hidden = false;
      $("download-recording").hidden = !record.audio?.blob;

      notice(
        "This workspace is missing from the server. Its local text, pending change and recording are preserved for download. Starting a new practice never replays them into another answer.",
      );
      return;
    }
    ownershipBlocked = !disk.owns(record);
    reviewBlocked = Boolean(draft.proposal);
    render();
    $("restore").hidden = !ownershipBlocked && !record.audio && !record.event;
    $("restore").textContent =
      record.audio || record.event
        ? "Resume previous work"
        : "Continue writing here";
    $("recovery-bar").hidden = $("restore").hidden;
    if (record.audio || record.event)
      notice(
        "A recording or change is waiting on this device. Choose Resume previous work to recover it.",
      );
    else if (ownershipBlocked)
      notice(
        "Your saved work is open. Continue here to use this tab; this stops recording in other open tabs.",
      );
    else if (!record.audio && !record.event) await act("resume", {}, false);
    return;
  }
  if (record.audio || record.event) {
    draft = record.state || (await api("/api/drafts/" + record.draftId));
    render();
    $("restore").hidden = false;

    notice(
      "A recording or change is waiting on this device. Choose Resume previous work to recover it.",
    );
    return;
  }
  const chosen = await api("/api/workspace", json("POST", {}));
  record = { draftId: chosen.id, state: chosen };
  await persist(true);
  draft = chosen;
  ownershipBlocked = false;
  reviewBlocked = Boolean(draft.proposal);
  render();
  // Resume refreshes confirmation binding, but page load must never start audio.
  await act("resume", {}, false);
}
async function begin() {
  await openWorkspace();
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
    if (!job || job.status === "interrupted") {
      if (isHostedVoice()) {
        if (!item.liveResult) {
          const controller = new AbortController();
          captureControllers.add(controller);
          try {
            item.liveResult = await restream(
              item,
              livePreview,
              controller.signal,
            );
            if (epoch !== captureEpoch) return;
            await persist();
          } finally {
            captureControllers.delete(controller);
          }
        }
        if (epoch !== captureEpoch) return;
        job = await uploadFinal(item, recovering);
      } else
        job = await api(
          "/api/drafts/" + item.draftId + "/audio/" + item.jobId,
          {
            method: "PUT",
            headers: {
              "Content-Type": "audio/wav",
              "X-Purpose": item.binding.purpose,
              "X-Nonce": item.binding.nonce,
              "X-Turn-Seq": String(item.binding.baseTurnSeq),
            },
            body: item.blob,
          },
        );
    }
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
        "Recognition was interrupted. Your recording is retained. Choose Reconnect.",
      );
    if (job.status !== "ready")
      throw Object.assign(
        new Error(
          job.status === "failed"
            ? "I could not recognise that recording. Please try again."
            : "Recording is incomplete. Reconnect or choose Stop.",
        ),
        { terminal: ["failed", "cancelled"].includes(job.status) },
      );
    if (!job.applied)
      await act(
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
    if (!recovering) await presentState();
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
      audio.status("The recording did not finish. Please try again.");
      await act(
        e.status === 409 ? "reprompt" : "input_failed",
        e.status === 409
          ? {
              reason:
                "The recording's context changed. Read or listen to the current text again.",
            }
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
      "Another tab changed this work. Read again or reconnect before continuing.",
    );
  if (audio.capturePromise) {
    audio.end();
    return;
  }
  if (offline || busy || activeJob)
    throw new Error("Finish the current recording first.");
  if (record.audio) {
    $("reconnect").hidden = false;
    throw new Error(
      "A recording is waiting for recognition. Reconnect or choose Stop.",
    );
  }
  if (!draft) return;
  if (draft.mode === "reading_back")
    throw new Error(
      "Listen to the full read-back first. In screen-reader mode, read the text and then enable your reply.",
    );
  const epoch = ++captureEpoch;
  const purpose = draft.capturePurpose;
  if (!purpose) throw new Error("Review the complete proposal first.");
  const binding = { purpose, nonce: draft.nonce, baseTurnSeq: draft.turnSeq };
  const jobId = newId();
  audio.unlock();
  voiceSession = true;
  const { blob, stream } = await captureFromMicrophone(purpose, {
    draftId: draft.id,
    jobId,
    binding,
  });
  try {
    if (epoch !== captureEpoch) return;
    if (!blob) {
      voiceSession = false;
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
        "No speech detected. Microphone off. Open the microphone to try again.";
      await speakNotice(
        "No speech detected. Microphone off. Open the microphone to try again.",
      );
      return;
    }
    const item = {
      draftId: draft.id,
      jobId,
      binding,
      blob,
      ...(stream ? { ticketId: stream.token.ticketId } : {}),
    };
    record.audio = item;
    try {
      await persist();
    } catch (e) {
      if (e.name === "OutboxBusy" && record.audio === item) record.audio = null;
      throw e;
    }
    if (epoch !== captureEpoch) return;
    if (stream) {
      item.liveResult = await stream.finish();
      if (epoch !== captureEpoch) return;
      await persist();
      if (epoch !== captureEpoch) return;
    }
    $("audio-status").textContent =
      "Recording retained on this device. Recognising your words…";
    await processAudio(item);
  } catch (e) {
    if (record.audio && epoch === captureEpoch) $("reconnect").hidden = false;
    throw e;
  } finally {
    stream?.close();
    hostedStreams.delete(stream);
    livePreview();
  }
}
async function stop({ cancelRetained = true } = {}) {
  voiceSession = false;
  stopSerial++;
  clearInterval(processingTimer);
  processingTimer = null;
  pausedPlayback =
    draft?.mode === "reading_back" && segmentIndex < draft.speech.length
      ? { draftId: draft.id, turnSeq: draft.turnSeq, index: segmentIndex }
      : null;
  captureEpoch++;
  playEpoch++;
  for (const controller of captureControllers) controller.abort();
  cancelHosted();
  audio.stop();
  audio.status("Stopped. Microphone off. Nothing was approved.");
  const jobId = activeJob || (cancelRetained ? record.audio?.jobId : null);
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
  if (reviewBlocked)
    throw new Error("Read or listen to the latest proposal first.");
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
    if (missingWork || linkedWork) {
      const previousId = record.draftId;
      const chosen =
        linkedWork || (await api("/api/workspace", json("POST", {})));
      const next = { draftId: chosen.id, state: chosen };
      if (missingWork) await disk.startAfterMissingWork(record, next);
      else await disk.acquire(next);
      record = next;
      ownershipChannel?.postMessage({
        type: "claim",
        draftId: chosen.id,
        previousDraftId: previousId,
      });
      draft = chosen;
      ownershipBlocked = false;
      reviewBlocked = Boolean(draft.proposal);
      missingWork = linkedWork = null;
      $("recovery-bar").hidden = true;
      history.replaceState({}, "", location.pathname);
      render();
      await act("resume");
      return;
    }
    const saved = await disk.claim();
    if (stoppedAtStart !== stopSerial) return;
    record = saved;
    ownershipBlocked = false;
    ownershipChannel?.postMessage({ type: "claim", draftId: record.draftId });
    $("restore").hidden = true;
    $("recovery-bar").hidden = true;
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
        if (!isAudio) notice(e.message + " Read the current text again.");
      }
      if (stoppedAtStart !== stopSerial) return;
      const latest = await api("/api/drafts/" + draft.id);
      if (stoppedAtStart !== stopSerial) return;
      draft = latest;
      record.state = latest;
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
    if (!response.ok) throw new Error("Could not check speech readiness.");
    const h = await response.json();
    const s = h.recognition.state;
    const wasReady = recognitionReady;
    recognitionReady = s === "ready";
    if (!audio.gate && !activeJob && !audio.source) {
      if (!recognitionReady)
        $("audio-status").textContent = ui(
          s === "preparing"
            ? "Speech recognition is preparing. Choose Type instead below while it loads."
            : "Speech recognition is unavailable. Choose Type instead below, or retry speech setup.",
        );
      else if (!wasReady)
        $("audio-status").textContent = ui(
          "Microphone ready. Choose Start dictation when you are ready to speak.",
        );
    }
    lockControls();
    const voice =
      h.synthesis.languages?.[
        (draft?.language || "en") === "en" ? "en" : "hi"
      ] || h.synthesis;
    $("speech-health").textContent =
      "Recognition: " +
      s +
      " · Voice: " +
      voice.state +
      (h.recognition.model ? " · " + h.recognition.model : "") +
      (h.recognition.detail ? " · " + h.recognition.detail : "");
    $("health-label").textContent =
      voice.state === "ready"
        ? "Voice & connection status"
        : "Voice preparing or unavailable — see status";
    $("speech-retry").hidden = s !== "error" && voice.state !== "error";
    if (s === "ready" && voice.state === "ready") next = 15000;
    if (s === "unconfigured") {
      next = 60000;
      $("audio-status").textContent = audio.usesBrowserVoice()
        ? "Browser read-aloud selected. Online transcription is unavailable; type your answer."
        : "Online voice is not connected yet. Type below or use your screen reader.";
      $("health-label").textContent = "Online voice is not connected yet";
    }
  } catch {
    recognitionReady = false;
    lockControls();
    $("speech-health").textContent =
      "Speech status is unavailable. You can still type and use your screen reader.";
    $("speech-retry").hidden = false;
  } finally {
    clearTimeout(healthTimer);
    healthTimer = setTimeout(health, next);
  }
}
function setup() {
  setupVoiceChoices(audio, () => {
    if (audio.gate || captureRequests || activeJob || record.audio) return;
    voiceSession = false;
    playEpoch++;
    audio.stop();
    notice();
    $("use-browser-voice").hidden = true;
    audio.status(
      "Voice choice changed. Choose Listen to voice to preview it. Microphone off.",
    );
  });
  $("use-browser-voice").onclick = () =>
    run(async () => {
      if (audio.gate || captureRequests || activeJob || record.audio) return;
      const choice = $("voice-output");
      choice.value = "browser";
      choice.dispatchEvent(new Event("change"));
      audio.unlock();
      await presentState(0, false, true);
    });
  if (ownershipChannel)
    ownershipChannel.onmessage = ({ data }) => {
      if (
        data?.type !== "claim" ||
        !draft ||
        (data.draftId !== draft.id && data.previousDraftId !== draft.id)
      )
        return;
      ownershipBlocked = true;
      voiceSession = false;
      stopSerial++;
      captureEpoch++;
      playEpoch++;
      for (const controller of captureControllers) controller.abort();
      cancelHosted();
      clearInterval(processingTimer);
      processingTimer = null;
      activeJob = null;
      audio.stop();
      pausedPlayback = null;
      $("restore").hidden = false;
      $("restore").textContent = "Continue writing here";
      $("recovery-bar").hidden = false;
      render();
      notice(
        "Writing continued in another tab. Use that tab, or deliberately continue here.",
      );
    };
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
        : ["choose_sentence", "delete", "help"].includes(c.action)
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
  $("begin").onclick = () => run(bootstrap);
  $("restore").onclick = () => run(recover);
  $("readback-enabled").onchange = () =>
    run(async () => {
      try {
        await act(
          "readback_setting",
          { enabled: $("readback-enabled").checked },
          false,
        );
      } finally {
        $("readback-enabled").checked = draft?.readbackEnabled === true;
      }
    });
  $("notice-close").onclick = () => {
    notice();
    ($("mic").disabled ? $("answer-title") : $("mic")).focus();
  };
  $("recovery-close").onclick = () => {
    $("recovery-bar").hidden = true;
    $("settings-toggle").focus();
  };
  $("resume-workspace").onclick = () => {
    const needsRecovery = Boolean(
      ownershipBlocked ||
        record.audio ||
        record.event ||
        missingWork ||
        linkedWork,
    );
    closeSettings(needsRecovery ? $("restore") : $("answer-title"));
    if (needsRecovery) {
      $("recovery-bar").hidden = false;
      $("restore").hidden = false;
      $("restore").focus();
    } else $("answer-title").focus();
  };

  $("download-recovery").onclick = () =>
    run(async () => {
      const copy = await disk.previousRecovery();
      if (!copy) {
        notice("No local recovery copy is available.");
        return;
      }
      const url = URL.createObjectURL(
        new Blob(
          [
            JSON.stringify(
              {
                state: copy.state,
                pendingEvent: copy.event || null,
                recording: copy.audio
                  ? {
                      ...copy.audio,
                      blob: undefined,
                      audioAvailable: Boolean(copy.audio.blob),
                    }
                  : null,
              },
              null,
              2,
            ),
          ],
          {
            type: "application/json",
          },
        ),
      );
      const a = document.createElement("a");
      a.href = url;
      a.download = "apni-kalam-recovery.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  $("download-recording").onclick = () =>
    run(async () => {
      const copy = await disk.previousRecovery();
      if (!copy?.audio?.blob) {
        notice("No retained recording is available.");
        return;
      }
      const url = URL.createObjectURL(copy.audio.blob),
        a = document.createElement("a");
      a.href = url;
      a.download = "apni-kalam-recovery.wav";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  $("reconnect").onclick = () => run(recover);
  $("sr-mode").onchange = () => {
    try {
      localStorage.setItem("apni-narration", sr() ? "screen-reader" : "app");
    } catch {}
    if (!activeJob) captureEpoch++;
    playEpoch++;
    audio.stop();
    if (draft) render();
  };
  $("language").onchange = () =>
    run(async () => {
      const value = $("language").value;
      try {
        await act("language", { language: value }, false);
        await health();
        notice(
          draft.language === "en"
            ? "Language changed. Your saved words have not changed."
            : "Language changed. Your saved words have not changed.",
        );
      } finally {
        $("language").value = draft?.language || "hi";
      }
    });
  $("voice-preview").onclick = () =>
    run(async () => {
      if (captureRequests || audio.capturePromise || record.audio || activeJob)
        return;
      audio.unlock();
      await act("read_question");
    });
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
  $("use-reader").onclick = () => {
    $("sr-mode").checked = true;
    $("sr-mode").dispatchEvent(new Event("change"));
    $("use-reader").hidden = true;
    $("read-done").focus();
  };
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
      notice("Microphone ready.");
    });
  $("speech-retry").onclick = () =>
    run(async () => {
      await api("/api/speech/retry", { method: "POST" });
      await health();
    });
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
        if (document.documentElement.dataset.hosted === "pending") return;
      }
      audio.unlock();
      captureEpoch++;
      playEpoch++;
      audio.stop();
      await audio.play(
        "/api/drafts/" +
          encodeURIComponent(draftId) +
          "/feedback/" +
          encodeURIComponent(note.id) +
          "/audio",
        { text: note.text },
      );
    },
  });
  window.addEventListener("keydown", (e) => {
    if (e.altKey && !e.ctrlKey && !e.metaKey && e.key.toLowerCase() === "m") {
      e.preventDefault();
      if (!$("settings-panel").open && !$("mic").disabled) run(listen);
    }

    if (
      e.key === "?" &&
      !document.querySelector("dialog[open]") &&
      !e.ctrlKey &&
      !e.altKey &&
      !e.metaKey &&
      !e.target.closest?.(
        "input:not([type=checkbox]):not([type=radio]),textarea,select,[contenteditable=true]",
      )
    ) {
      e.preventDefault();
      toggleHelp();
    }
    if (e.key === "Escape") {
      e.preventDefault();
      if (closePanels()) return;
      run(() => stop({ cancelRetained: false }));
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
    voiceSession = false;
    audio.stop();
    lockControls();
    $("reconnect").hidden = false;
    notice("Connection lost. Microphone off. Choose Reconnect.");
  });
}
async function bootstrap() {
  try {
    offline = false;
    await loadLanguages();
    classroom = await api("/api/classroom");
    if (!setupDone) {
      setup();
      setupDone = true;
    }
    record = await disk.read();
    const recovery = await disk.previousRecovery();
    $("download-recovery").hidden = !recovery;
    $("download-recording").hidden = !recovery?.audio?.blob;
    $("restore").hidden = !record.draftId;
    await health();
    await openWorkspace();
    localize();
  } catch (e) {
    $("begin").hidden = false;
    throw e;
  }
}
$("begin").onclick = () => run(bootstrap);
$("reconnect").onclick = () => run(bootstrap);
run(bootstrap);
