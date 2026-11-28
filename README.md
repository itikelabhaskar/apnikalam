# Apni Kalam

**Your voice. Your words. Your decision.**

A Hindi voice-led homework prototype for students who find typing difficult,
including blind and low-vision learners. Speak an answer, hear the exact transcript,
inspect or repair its spelling, and approve the copy a teacher receives.
The app does not generate, translate, rewrite or grade answers.

## Start locally

Install Docker with Linux containers, then run from this repository root:

```sh
docker compose up --build -d
```

Open **http://localhost:8080**. No `.env`, API key, paid service or GPU is required.
Use `localhost` consistently: `127.0.0.1` has different browser storage.

The main screen and typed workflow open while speech prepares. First startup
downloads pinned public model files (about 1.62 GB for the default Turbo profile).
Wait for speech readiness before using the microphone. The model cache and
classroom database survive an ordinary stop/restart. First build/download needs
internet; warmed-up local inference does not call an external transcription API.

## Try the classroom

1. Select **Open my classroom**, a fictional student, then an assignment.
2. Use **Start dictation** and speak Hindi, or choose **Type instead**.
3. Listen to the literal read-back. Use **Repair words** to select a numbered word
   or phrase. Choose the teacher's exact spelling, spell by letter, or type a
   literal replacement. Review the proposed change before approving it.
4. Select **Review assignment**, check every answer including blanks, then confirm.
5. Open **Teacher**, sign in with the visible fictional-demo password `demo-kalam`,
   and open the matching receipt. Its answer and hash stay frozen after later edits.

**Text size** and **High contrast** persist across student, teacher and receipt
screens. **Use screen reader** mutes app narration; deliberately choose
**I've read it - enable reply** after reading. This action cannot detect whether
assistive technology finished speaking. **Esc** stops playback/capture and never
approves a change. Real handset and TalkBack usability still require human checks.

Teachers can add separate written feedback to a receipt. Students can select a
submitted copy and read or hear its notes. A note never changes the answer it
comments on. **Export class records (CSV)** produces a Sheets-compatible file;
there is no automatic Google account connection or grading service.

## Configuration

`.env.example` documents optional settings. The app starts without copying it.
`APNI_ASR_PROFILE=small` selects the lighter pinned comparison profile; `turbo` is
the current default. `APNI_PORT` changes the published port and `APNI_BIND` can
restrict it to loopback. Set `APNI_TEACHER_PASSWORD` for a non-demo classroom.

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

## Prototype limits

The roster is a fictional shared-device identity chooser, not pupil authentication.
This is not a multi-school production system. Speech can misrecognize words or
script; the read-back, repair and fresh approval are necessary. Browser and public-
corpus checks do not establish recognition accuracy for pupils, human intelligibility,
physical TalkBack performance or learning outcomes. A service-worker installation,
continuous spoken interruption and automatic Sheets synchronization are not shipped.

## Licence

Application code is MIT licensed. Dependencies, models and bundled fonts retain
their own licences; see [third-party notices](THIRD-PARTY.md).
