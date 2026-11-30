# Apni Kalam

**Your voice. Your words. Your decision.**

Imagine a student answering a science question by voice. They know what they want
to say, but dictation gets an important word wrong. For a blind learner, finding
and fixing that word can be a task of its own. They need to hear the question,
check the writing, and know exactly what reaches their teacher.

Apni Kalam is built for blind and low-vision people, starting with students
writing assignments in English and Hindi. The goal is to give learners control
over their own work, from the first spoken sentence to the copy they hand in.

**[Try the website](https://apnikalam.vercel.app/) ·
[Testing guide](docs/tester-guide.md) ·
[Full walkthrough](docs/walkthrough.md)**

## What works today

- **Hear and answer a question.** Open a ready-to-use practice task or a teacher's
  writing link. Dictate your own answer, with typing available when needed.
- **Check the exact words.** Read the answer aloud, inspect its spelling, or repair
  a word or phrase by number, letter, a teacher's word list, or typed replacement.
- **Move through the assignment by voice.** Say **next question** or
  **review assignment**. Supported commands are kept out of the answer.
- **Decide what to send.** Final review and **Send to teacher** are separate steps.
  The teacher receives a frozen copy; later edits leave that receipt unchanged.
- **Keep feedback separate.** Teachers can add notes, print a receipt and export
  class records as CSV. Notes never overwrite the learner's answer.

Settings offers English, Hindi in Devanagari, and Hindi written in Roman letters
(such as _kya_ and _kahan_). Roman Hindi is an editable phonetic rendering;
changing language never translates saved answers. Optional sentence-by-sentence
read-back is off initially. **Read again** remains available on request.

Large text, high contrast, keyboard controls and a screen-reader narration setting
support different ways of working. There is no name chooser or teacher password
in this prototype. Our next accessibility checks focus on physical screen readers
and learner-guided trials; see [accessibility progress](docs/accessibility.md).

## Try one complete assignment

1. Choose **Listen to question**.
2. Choose **Start dictation**, speak a sentence, then finish recording.
3. Use **Repair words** if needed. Check the proposed replacement before keeping it.
4. Say **review assignment**, check the complete copy, then **send to teacher**.
5. Open **Teacher** and the matching receipt to see the exact delivered answer.

**Settings** contains language, display, voice preview and read-back preferences.
**Alt + M** starts or finishes recording. **Esc** closes an open panel; otherwise
it stops playback and capture. It never sends an answer.

## Run locally

Install Docker with Linux containers, then run from the repository root:

```sh
docker compose up --build -d
```

Open **http://localhost:8080**. No API key, `.env` file or GPU is required.
The main screen and typed workflow work while speech prepares.

The first build and model download need internet: about 1.62 GB for Whisper Turbo
and 93.4 MB for the neural voices. Wait for the speech-ready status before
dictating. After setup, local recognition and read-aloud work offline, with no
per-request API charges. Running the computer still has hardware, storage and
electricity costs. Models and classroom records persist through ordinary restarts.

The local app uses **Whisper large-v3-turbo** through faster-whisper/CTranslate2
for recognition and **Kokoro-82M** for speech. Both run on CPU. eSpeak supplies
phonemes to Kokoro; it is not the voice heard by the learner.

[`.env.example`](.env.example) documents optional port, bind and speech-profile
settings. `APNI_ASR_PROFILE=small` selects the pinned comparison profile, not our
experimental fine-tuned weights. The browser microphone needs `localhost` or
trusted HTTPS. Use `localhost` consistently because `127.0.0.1` has separate
browser storage.

The **website** demonstrates the same writing workflow using a separate hosting
adapter and Google speech services. Those services need internet and have quota
and availability limits. Settings also offers a selectable browser/device voice
for read-aloud; available languages and quality depend on the device. Hosting
code and credentials are not included in this repository. The Docker version is
the reproducible local build.

## Work on a smaller speech model

We completed a four-GPU fine-tuning experiment on a Hindi Whisper Small model
using 2,192 public Hindi-English recordings. The adapted model made fewer word
errors than stock Turbo on the same 189-recording evaluation. A separate host
test also measured faster responses.

We are working toward a smaller, faster offline model for everyday student use.
The model has also run on a Pixel 7 Pro. Our next focus is classroom vocabulary,
exact spelling and efficient phone inference, tested on fresh classroom phrases.
The prototype uses Turbo while we develop and test the smaller model. Our
[experiment report](docs/model-experiments.md) documents the completed training,
benchmark setup and results, with reproducible [training tools](training/README.md).

[Classroom research tools](docs/classroom-roadmap.md) also score paired transcripts
for lesson terms and misleading context, and prepare explicitly consented
correction candidates for audio review. They run on CPU without model downloads.

## Where we want to take it

- **Start with one teacher and one school.** Approach a Hindi-medium school or an
  accessibility organisation and recruit 5-10 blind and low-vision learners with
  school and family permission. Our planned six-week pilot will compare everyday
  assignments with students' usual workflow, tracking independent completion,
  correction time and exact teacher handoff. Grow through teacher introductions
  once the first school finds it useful.
- **Make offline speech practical on phones.** Continue adapting and quantizing
  smaller models, checking response time, memory, spelling and English-Hindi
  code-switching on real devices. A smaller model must earn its place through
  those checks.
- **Improve recognition without changing the learner's meaning.** Explore
  consented correction examples and subject vocabulary. Wispr's public research
  on [learning from corrections](https://wisprflow.ai/canto) and
  [using context without inserting unspoken terms](https://wisprflow.ai/canto-2)
  informs this direction. Its [product evaluation notes](https://wisprflow.ai/canto-1-results)
  also motivate measuring edits and waiting time alongside transcription errors.
  These are future experiments, not training methods already implemented here.
- **Support deaf and hard-of-hearing students too.** Explore a separate live
  classroom transcription mode, designed and tested with those learners. Live
  captions are a future feature, not part of the current assignment prototype.

## For contributors and reviewers

| Location    | Contents                                                           |
| ----------- | ------------------------------------------------------------------ |
| `server/`   | Writing turns, exact text, SQLite, local speech and teacher routes |
| `web/`      | Student and teacher interfaces, microphone, playback and recovery  |
| `tests/`    | Domain, API, browser, audio and synthetic-speech checks            |
| `training/` | Optional model-adaptation tools with separate dependencies         |
| `docs/`     | Architecture, testing, accessibility and model evidence            |

See [architecture](docs/architecture.md), [testing](docs/testing.md),
[contributing](CONTRIBUTING.md) and the
[submission checklist](docs/delivery-checklist.md).

The current release is for anonymous assignment practice. Our planned school
pilots will evaluate speech quality, independent task completion and accessibility
with learners and teachers, alongside the automated checks. School rollout also
includes access control, consent and data-retention design.

## Licence

Application code is MIT licensed. Models, dependencies and fonts retain their own
licences; see [third-party notices](THIRD-PARTY.md).
