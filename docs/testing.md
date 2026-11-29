# Testing

Use a disposable Compose project and unused port for tests that create classroom
records. Keep the same project name in every command. In PowerShell:

```powershell
$env:APNI_PORT = '18092'
docker compose -p apni-kalam-check up --build -d
docker compose -p apni-kalam-check --profile test run --build --rm test pytest -q
docker compose -p apni-kalam-check --profile test run --rm test pytest -q -m browser
docker compose -p apni-kalam-check --profile test run --rm test pytest -q -m real_speech
node tests/audio-boundary.mjs
node tests/review-audio.mjs
```

Run `npm ci --ignore-scripts` before browser tests; the test profile mounts the
pinned development-only axe-core scanner. Automated WCAG A/AA checks cover the
English, Hindi and Roman Hindi initial/proposal states, supplemented by keyboard,
Stop, focus and 320px large-text reflow checks. They do not establish WCAG
conformance or real screen-reader usability. See [accessibility](accessibility.md).

For real-engine checks, wait until recognition and synthesis report ready in
`/api/health`. The test image installs its pinned headless browser and dependencies.
The normal default pytest markers exclude browser and real-speech cases; explicitly
select them as shown. The complete selection is `-m 'browser or not browser'`.

Domain/API tests use temporary SQLite databases. Controller fixtures use real
browser capture/state with explicitly scripted recognition. Separate real-speech
cases send generated audio through the actual decoder/model. These layers verify
different things and must not be described as human or pupil trials.

The unmarked intent/interaction cases exercise the real read-back-OFF default.
Existing confirmation, repair and recovery cases marked `readback_on` configure
only their initial fixture preference to ON; the real reducer, API and bindings
still run. Both contracts are intentional. Default-flow browser cases cover spoken
command routing, draft-only storage, a separate final send, remove/undo, optional
read-back persistence, panel dismissal, focus and narrow-screen settings.

Coverage includes direct anonymous entry, language-bound recordings, English and
Hindi commands, Roman phonetic proposals, exact Hindi/Latin repair, delayed/stale responses, approval
replay, offline retained audio, keyboard focus, assignment versions, immutable
teacher receipts, persistent display controls, receipt-bound notes and retry IDs,
large-text narrow reflow, direct teacher access and formula-safe exports.

Human checks still needed: fresh English/Hindi/code-mixed speech, actual command accuracy,
read-back comprehension and echo, physical handset/TalkBack, and pupil/teacher task
outcomes. Public read-speech results cannot replace these checks.

CI uses the lightweight `unit-test` image target: it installs the Python test
packages but skips Chromium and its system-library download. The optional `test`
target retains the browser tooling for full UI and real-engine checks.
