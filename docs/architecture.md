# Architecture

The web service serves the interface and owns SQLite. A separate local speech
service runs pinned faster-whisper/CTranslate2 CPU recognition and Kokoro-82M
neural speech via ONNX Runtime. eSpeak NG supplies phonemes, never output audio.
The application starts without credentials and keeps its main screen available
while model setup runs in the background.

The browser captures mono PCM through an AudioWorklet and retains a bounded
unacknowledged operation/recording for recovery. The server issues the capture
purpose and nonce. With answer read-back off, current dictation enters the editable
draft immediately. It never sends a teacher copy. With read-back on, a transcript
stays pending until a fresh bound approval. Recovered dictation always stays pending;
retained recordings never execute commands or approvals.

Direct entry creates or reopens an anonymous, cookie-bound practice workspace.
There is no name or assignment picker. Language (`en`, `hi`, `hi-Latn`) is part of
the recording's authoritative binding. Changing it refreshes the turn nonce and
cannot cross an active recording or pending proposal. Roman Hindi conversion runs
after command parsing and retains the raw transcript alongside its editable text.
Typed text, teacher word-list spellings and approved sentences stay literal.

Passive tabs never acquire an existing workspace. An explicit continue/recover
action claims its durable outbox and broadcasts the takeover to stop another
tab's live capture. A reviewed copy includes its presented question and language;
changing these advances the copy revision without rewriting approved sentences.

Complete supported bare commands and bounded Kalam variants are parsed before
answer text. The observed `column` wake mishearing is accepted only with a complete
known command; unknown strong-wake phrases are reprompted. Ordinary text remains
literal. Next question advances, or opens review at the end of the assignment.

Optional read-back completion arms a fresh reply nonce. Without read-back, a review
or repair proposal supplies its fresh reply nonce immediately. A full-assignment
review freezes canonical JSON and its
SHA-256; the teacher receipt and print page read that snapshot. Later edits produce
new revisions, leaving old receipts unchanged.

Native Help popovers and Settings dialogs own their dismissal and focus. These
presentation actions do not change draft ownership, discard audio or delete data.
Sentence removal is an explicit, undoable content operation. A stopped voice session
cannot reopen capture merely because a separate playback finishes.

Word/range replacement uses server token numbers and Unicode offsets. NFC and
outer trimming are applied at ingestion; internal text, script and mistakes remain
literal. Inspection exposes letters, signs, spaces and case rather than rewriting
the student's answer.

The teacher desk, authoring, notes and exports open directly in the local prototype;
there is no password or login session. Same-origin write checks remain. Feedback is appended in a
separate table and is scoped to a delivered receipt. Students select a receipt
belonging to their draft. Note playback cannot interrupt a live or starting capture.
An unacknowledged teacher note retains its operation ID across same-tab reloads.

The class-record CSV reads frozen snapshots and neutralizes spreadsheet formula
prefixes without changing stored answers. It is a manual export, not account sync.

The anonymous browser workspace is not student authentication. Real school deployment
needs an agreed access, consent, retention and backup design. No production
confidentiality or educational-outcome claim is made by this prototype.
