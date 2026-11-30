// Presentation only. Server proposals, exact text and audio binding stay authoritative.
import { ui, interfaceLanguage } from "./language.js";
export const actionLabels = {
  choose_words: "Repair words",
  choose_sentence: "Choose a saved sentence",
  inspect: "Inspect exact spelling",
  glossary: "Teacher's word list",
  spell: "Spell by letter",
  delete: "Delete sentence",
  undo: "Undo last change",
  repeat: "Read again",
  cancel: "Cancel change",
  help: "Hear command help",
  submit: "Review assignment",
  read_question: "Listen to question",
  previous_question: "Previous question",
  next_question: "Next question",
  page_next: "Next page",
  page_previous: "Previous page",
  switch: "Switch student or assignment",
};

export const modeLabels = {
  idle: "Ready for your words",
  reading_back: "Listen and review",
  awaiting_reply: "Your decision",
  rejected: "Try again or repair",
  words: "Select words",
  replacement: "Choose a replacement",
  glossary: "Teacher's word list",
  spelling: "Build the exact spelling",
  sentences: "Select a sentence",
};

export function contextView(draft, makeButton) {
  const list = document.getElementById("question-list");
  list.replaceChildren();
  for (const [index, question] of draft.assignment.questions.entries()) {
    const answered = draft.sentences.some((s) => s.question === index);
    const control = makeButton(
      `${index + 1}. ${question.text} - ${ui(answered ? "Draft answer" : "Not answered yet")}`,
      "question",
      { number: index + 1 },
    );
    control.lang = draft.language || "hi";
    control.dataset.focusKey = "question:" + index;
    if (index === draft.question) control.setAttribute("aria-current", "step");
    control.dataset.requiresSettled = "true";
    list.append(control);
  }
  const words = document.getElementById("question-glossary");
  words.replaceChildren();
  for (const entry of draft.assignment.questions[draft.question].glossary) {
    const item = document.createElement("li");
    item.textContent = entry.literal; // Never translate an exact teacher spelling.
    words.append(item);
  }
  if (!words.children.length) {
    const item = document.createElement("li");
    item.lang = "en";
    item.textContent = "No word list for this question.";
    words.append(item);
  }
  const proposal = draft.proposal;
  document.getElementById("approval-note").textContent = ui(
    draft.readbackEnabled
      ? "Wait for the full read-back, or read the text in screen-reader mode. No change is saved yet."
      : proposal?.kind === "submit"
        ? "Check your complete draft. Choose Send only when this copy is ready."
        : "Check this proposed change before applying it.",
  );
  document.getElementById("yes").textContent =
    {
      submit: "Confirm and send to teacher",
      replace: "Apply this change",
      delete: "Confirm deletion",
      undo: "Confirm undo",
    }[proposal?.kind] || "Approve sentence";
  document.getElementById("yes").textContent = ui(
    document.getElementById("yes").textContent,
  );
  document.getElementById("no").textContent =
    proposal?.kind === "submit" ? "Return to my answer" : "Change it";
  document.getElementById("no").textContent = ui(
    document.getElementById("no").textContent,
  );
  for (const id of ["yes", "no"])
    document.getElementById(id).lang = interfaceLanguage();
  const repairing = ["replacement", "spelling"].includes(draft.mode);
  const typed = document.getElementById("typed");
  document.getElementById("typed-label").textContent = repairing
    ? "Exact replacement for the selected words"
    : "Your sentence";
  document.getElementById("typed-submit").textContent = repairing
    ? "Preview this replacement"
    : draft.readbackEnabled
      ? "Read back this text"
      : "Add to draft";
  typed.querySelector("summary").textContent = repairing
    ? "Type a replacement"
    : "Type instead";
  if (repairing) typed.open = true;
  document.getElementById("editor").dataset.mode = draft.mode;
  document.getElementById("answer-card").dataset.proposal =
    proposal?.kind || "none";
  const feedback = document.getElementById("student-feedback");
  const receipts = draft.deliveredReceipts || [];
  feedback.hidden = !receipts.length;
  const picker = document.getElementById("feedback-receipt");
  const previous = picker.value;
  picker.replaceChildren();
  for (const receipt of receipts) {
    const option = document.createElement("option");
    option.value = receipt.id;
    option.textContent =
      receipt.receipt + " - revision " + receipt.contentRevision;
    picker.append(option);
  }
  if (receipts.some((r) => r.id === previous)) picker.value = previous;
  const selected = picker.value;
  if (feedback.dataset.receipt !== selected) {
    feedback.dataset.receipt = selected;
    document.getElementById("feedback-list").replaceChildren();
    document.getElementById("feedback-status").textContent =
      "Check for notes on your submitted copy.";
  }
}
