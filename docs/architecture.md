# Architecture

The web service serves the interface and owns SQLite. A separate local speech
service runs pinned faster-whisper/CTranslate2 CPU inference and eSpeak NG Hindi.
The application starts without credentials and keeps its main screen available
while model setup runs in the background.

The browser captures mono PCM through an AudioWorklet and retains a bounded
unacknowledged operation/recording for recovery. The server issues the capture
purpose and nonce. Recognition results are proposals, not saved answers.

Read-back completion arms a fresh reply nonce. Only an explicit bound approval can
save the proposed content. A full-assignment review freezes canonical JSON and its
SHA-256; the teacher receipt and print page read that snapshot. Later edits produce
new revisions, leaving old receipts unchanged.

Word/range replacement uses server token numbers and Unicode offsets. NFC and
outer trimming are applied at ingestion; internal text, script and mistakes remain
literal. Inspection exposes letters, signs, spaces and case rather than rewriting
the student's answer.

Teacher sessions protect authoring, notes and exports. Feedback is appended in a
separate table and is scoped to a delivered receipt. Students select a receipt
belonging to their draft. Note playback cannot interrupt a live or starting capture.
An unacknowledged teacher note retains its operation ID across same-tab reloads.

The class-record CSV reads frozen snapshots and neutralizes spreadsheet formula
prefixes without changing stored answers. It is a manual export, not account sync.

The shared fictional roster is not student authentication. Real school deployment
needs an agreed access, consent, retention and backup design. No production
confidentiality or educational-outcome claim is made by this prototype.
