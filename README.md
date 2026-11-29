# Apni Kalam

**Your voice. Your words. Your decision.**

A voice-led writing prototype for students who find typing difficult,
including blind and low-vision learners. Speak an answer, hear the exact transcript,
inspect or repair its spelling, and approve the copy a teacher receives.
The app does not generate or grade answers. Roman Hindi offers an explicitly
reviewable phonetic conversion of recognised Hindi; it never changes saved words.

## Start locally

Install Docker with Linux containers, then run from this repository root:

```sh
docker compose up --build -d
```

Open **http://localhost:8080**. No `.env`, API key, paid service or GPU is required.
Use `localhost` consistently: `127.0.0.1` has different browser storage.

The main screen and typed workflow open while speech prepares. First startup
downloads pinned public model files (about 1.62 GB for Turbo and 93.4 MB for the
neural voices).
Wait for speech readiness before using the microphone. The model cache and
classroom database survive an ordinary stop/restart. First build/download needs
internet; warmed-up local inference does not call an external transcription API.

## Try writing

1. Open the app. A fictional science question is already ready; no name, roster
   or assignment selection is required. You supply every answer.
2. Use **Start dictation** and speak, or choose **Type instead**. In **Language &
   accessibility**, choose English, Hindi in Devanagari, or Hindi in Roman letters.
3. Listen to the literal read-back. Use **Repair words** to select a numbered word
   or phrase. Choose the teacher's exact spelling, spell by letter, or type a
   literal replacement. Review the proposed change before approving it.
4. Select **Review assignment**, check every answer including blanks, then confirm.
5. Open **Teacher** directly and open the matching receipt. No password or sign-in
   is required. Its answer and hash stay frozen after later edits.

**Language & accessibility** contains text size, high contrast, voice preview
and screen-reader controls. Display preferences persist across student, teacher and receipt
screens. **Use screen reader** mutes automatic app narration; explicit Listen,
Read again, spelling and voice-help actions still play on request. Deliberately choose
**I've read it - enable reply** after reading. This action cannot detect whether
assistive technology finished speaking. **Esc** stops playback/capture and never
approves a change. **Alt + M** starts/finishes recording. Real handset and TalkBack
usability still require human checks. A reopened tab shows the saved question
directly; **Continue writing here** deliberately transfers recording ownership.

Teachers can add separate written feedback to a receipt. Students can select a
submitted copy and read or hear its notes. A note never changes the answer it
comments on. **Export class records (CSV)** produces a Sheets-compatible file;
there is no automatic Google account connection or grading service.

## Configuration

`.env.example` documents optional settings. The app starts without copying it.
`APNI_ASR_PROFILE=small` selects the lighter pinned comparison profile; `turbo` is
the current default. `APNI_PORT` changes the published port and `APNI_BIND` can
restrict it to loopback. The teacher desk is open in this trusted local prototype.

The browser microphone requires `localhost` or trusted HTTPS. A plain HTTP LAN
address is not a secure microphone origin. A public deployment is not bundled.

## Repository guide

| Location         | Purpose                                                                 |
| ---------------- | ----------------------------------------------------------------------- |
| `server/`        | Authoritative turns, exact text, SQLite, speech and teacher routes      |
| `web/`           | Student and teacher interfaces, capture, recovery, display and feedback |
| `tests/`         | Domain, API, browser, audio-boundary and synthetic speech checks        |
| `training/`      | Optional reproducible speech-adaptation tools; separate dependencies    |
| `docs/`          | Architecture, testing, model evidence and delivery checklist            |
| `THIRD-PARTY.md` | Runtime/model/font sources and licences                                 |

See [architecture](docs/architecture.md), [testing](docs/testing.md),
[model experiments](docs/model-experiments.md), and
[contribution policy](CONTRIBUTING.md).
The [walkthrough](docs/walkthrough.md) covers the complete writing, repair and
teacher-receipt journey. See [accessibility checks and limits](docs/accessibility.md).

## Prototype limits

The browser workspace is anonymous, not pupil authentication. Existing classroom
authoring APIs and older drafts remain compatible, without a student-picker screen.
This is not a multi-school production system. Speech can misrecognize words or
script; the read-back, repair and fresh approval are necessary. Browser and public-
corpus checks do not establish recognition accuracy for pupils, human intelligibility,
physical TalkBack performance or learning outcomes. A service-worker installation,
continuous spoken interruption and automatic Sheets synchronization are not shipped.
Roman Hindi spelling is phonetic and editable. Use **Inspect exact spelling**
before approving uncertain words. Voices are local neural speech; unavailable
voices show their state rather than switching to robotic audio.

## Licence

Application code is MIT licensed. Dependencies, models and bundled fonts retain
their own licences; see [third-party notices](THIRD-PARTY.md).
