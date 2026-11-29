// Feedback failures never enter the dictation error handler or cancel a capture.
export function wireStudentFeedback({ state, playNote }) {
  const $ = (id) => document.getElementById(id);
  let epoch = 0;
  const current = (draftId, receiptId, generation) =>
    state().draft?.id === draftId &&
    $("feedback-receipt").value === receiptId &&
    generation === epoch;
  $("feedback-receipt").onchange = () => {
    epoch++;
    $("feedback-list").replaceChildren();
    $("feedback-status").textContent =
      "Check for notes on this submitted copy.";
    $("feedback-refresh").disabled = false;
  };
  $("feedback-refresh").onclick = async () => {
    const draftId = state().draft?.id;
    const receiptId = $("feedback-receipt").value;
    if (!draftId || !receiptId) return;
    const generation = ++epoch;
    $("feedback-refresh").disabled = true;
    try {
      const result = await fetch(
        "/api/drafts/" +
          encodeURIComponent(draftId) +
          "/feedback?receiptId=" +
          encodeURIComponent(receiptId),
      );
      if (!result.ok)
        throw new Error(
          "Could not load teacher notes. Your answer and recording are unchanged.",
        );
      const response = await result.json();
      if (!current(draftId, receiptId, generation)) return;
      if (response.receiptId !== receiptId)
        throw new Error("The notes do not match this submitted copy.");
      $("feedback-list").replaceChildren();
      for (const note of response.notes) {
        const item = document.createElement("article");
        const text = document.createElement("p");
        text.textContent = note.text;
        text.className = "literal";
        const listen = document.createElement("button");
        listen.textContent = "Listen to teacher note";
        listen.type = "button";
        listen.disabled = state().busy;
        listen.onclick = async () => {
          if (!current(draftId, receiptId, generation)) return;
          const now = state();
          if (now.busy || now.capturing || now.draft?.proposal) {
            $("feedback-status").textContent =
              "Finish or cancel the current recording or proposal before listening to feedback.";
            return;
          }
          try {
            await playNote(note, draftId);
          } catch (error) {
            if (
              error.name !== "AbortError" &&
              current(draftId, receiptId, generation)
            )
              $("feedback-status").textContent =
                "Could not play this teacher note. Your answer is unchanged.";
          }
        };
        item.append(text, listen);
        $("feedback-list").append(item);
      }
      if (!response.notes.length)
        $("feedback-list").textContent = "No teacher notes yet.";
      $("feedback-status").textContent =
        "Notes for submitted receipt " + response.receipt;
    } catch (error) {
      if (current(draftId, receiptId, generation))
        $("feedback-status").textContent = error.message;
    } finally {
      if (generation === epoch) $("feedback-refresh").disabled = false;
    }
  };
}
