# Accessibility checks and limits

The interface is designed around a question, one microphone control, an editable
literal draft and a separate final decision. Optional answer read-back adds a
per-sentence listen/confirm step; it is off initially. Name and assignment-selection gates have been
removed from the writing journey. Audio begins on request. Escape closes an open
panel; outside a panel it stops speech and live recording without approving content
or deleting an idle retained recording.

Checks cover keyboard operation and focus order; screen-reader narration choice;
visible labels, names and states; language tags; large text and high contrast;
320-CSS-pixel reflow; no automatic page-load audio; capture and delayed-response
guards; and an explicit screen-reader path when neural speech is unavailable.
Primary reference: [W3C WCAG 2.2 quick reference](https://www.w3.org/WAI/WCAG22/quickref/).

The automated suite uses pinned axe-core with WCAG A/AA tags on the English,
Devanagari Hindi and Roman Hindi initial/proposal screens. Results describe the
scanned states only. Keyboard and recovery tests exercise real browser code with
scripted recognition and explicitly silent carrier audio. Separate tests exercise
actual neural synthesis and the recognizer with generated input.

No automated scan establishes usable independent completion by a blind learner.
Physical screen readers, human listening, fresh speech, echo, mobile microphone
origins and a learner/teacher handoff still need direct trials. A read-back can
verify pronunciation but not reliably distinguish homophones or script errors;
exact spelling inspection and literal repair remain essential.
