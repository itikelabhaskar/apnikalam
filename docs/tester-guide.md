# Testing and setup guide

Start with the website. A local installation is optional for finding and reporting
website bugs.

## 1. Get access

While the repository is private, sign in to GitHub with the invited account and
accept the collaborator invitation for
[itikelabhaskar/apnikalam](https://github.com/itikelabhaskar/apnikalam/invitations).
Then open the [repository](https://github.com/itikelabhaskar/apnikalam). If it shows
404, check the signed-in account and accept the invitation first.

The default working branch is `feat/guided-writing`. It contains the current local
application; there is no need to switch to `main`.

## 2. Test the website without installing anything

Open **https://apnikalam.vercel.app/** in a current Chrome, Edge or Brave window.
Use a normal browser window consistently so saved work remains available. Allow
the microphone when you choose **Start dictation**. A headset helps prevent the
microphone from hearing the app's voice. A phone can test this HTTPS link too.

No app login, teacher password, Docker, GitHub token or model API key is needed to
use the site. GitHub access is for source code and bug reports.

Use fictional answers. Online audio and passages read aloud go to the site's
speech provider. Each browser profile has its own practice space: open Teacher in
the same browser/profile to see your submitted copy. Another computer or private
window will not automatically see it. Keep site data until you have captured a bug.

If **Continue writing here** appears, choose it when you want this tab to take over
the saved work. Merely opening a second tab should not interrupt a recording.

## 3. First testing pass

Record what actually happens. A failed recognition or an unpleasant voice is useful
feedback, even when the app recovers successfully.

| Check                 | What to try                                                                                                                   | Expected result                                                                                                                                   |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| Open and listen       | Open the site; choose **Read question** or **Listen to question**.                                                            | The question is ready without picking a name. Audio plays only when requested; listening does not open the mic.                                   |
| Dictate               | Start dictation; say “Plants use sunlight and water.” Finish recording or pause.                                              | Recording status is clear. The recognized words enter an editable draft; nothing is sent to the teacher yet. Record any missing or changed words. |
| Voice intent          | With the mic open, say “Kalam, review assignment.”                                                                            | Review opens. The command is not appended to the answer. Say **next question** on another attempt; on the last question it should open review.    |
| Repair                | Return to writing, choose **Repair words**, select one word, and propose a replacement. Try **Inspect exact spelling**.       | The intended word/range is selected; case and spelling are visible. The repair can be checked before committing it.                               |
| Send                  | Open **Review assignment**, inspect the copy, then choose **Send to teacher**.                                                | Review and sending are separate decisions. A receipt appears only after Send.                                                                     |
| Teacher copy          | Open Teacher, then the matching receipt. Add a separate note; inspect print/PDF and CSV.                                      | Exact reviewed text is preserved. The note and later edits do not change the old receipt. CSV is a manual export.                                 |
| Settings and keyboard | Try large text, high contrast, English/Hindi/Roman Hindi, voice preview, Tab/Enter, Help, Settings, outside click and Escape. | Controls stay readable, focus is visible and returns when panels close. Language changes do not rewrite an existing answer.                       |
| Optional read-back    | Turn on **Read my answer back for confirmation** in Settings, then dictate another sentence.                                  | This setting starts off. When enabled, the sentence waits for a deliberate decision after read-back.                                              |
| Stop and recovery     | Stop during recording, playback and processing. Reload after an interrupted request; try Reconnect.                           | Stop never means approval. Retained work has a visible recovery path; old yes/no recordings must not send a copy.                                 |
| Reload and tabs       | Reload saved work; open a second tab. Deliberately continue in one tab.                                                       | Saved text remains, ownership is explicit, and an old tab cannot silently overwrite newer work.                                                   |

Also try a sentence with punctuation, a repeated word, **DNA** versus **dna**, a
longer natural answer, Hindi and code-mixed speech. If a sentence itself sounds
like a command, prefix it with **dictate**. See the full
[walkthrough](walkthrough.md) for repair commands and language examples.

If using a screen reader, test the real reading/focus order and announcements.
**Use screen reader** mutes automatic app narration; explicit Listen/Read requests
still play. With sentence read-back enabled, **I've read it – enable reply** is a
manual step. Automated checks do not prove that the blind/low-vision experience
works well. Report confusing instructions, repeated prompts, unclear recording
states and hard-to-understand pronunciation.

## 4. Run this repository locally (optional)

This repository contains the complete keyless Docker application and its tests.
The deployed website uses a separate hosted speech/storage adapter, which is not
in this repository. Local and hosted speech can differ in speed, wording and
recognition. Always identify **website** or **local Docker** in a bug report.
Cloning this repository does not recreate the production hosting configuration.

### Download and start

1. Install and start [Docker Desktop](https://docs.docker.com/desktop/).
   On Windows, follow Docker's [Windows setup instructions](https://docs.docker.com/desktop/setup/install/windows-install/)
   and use Linux containers/WSL 2. Let the Docker engine finish starting.
2. Open the private repository on GitHub. Choose **Code → Download ZIP** and extract
   it, or clone it using Git/GitHub Desktop after signing in. For command-line Git:

   ```sh
   git clone https://github.com/itikelabhaskar/apnikalam.git
   cd apnikalam
   ```

   Authenticate through Git's browser prompt if requested. For a ZIP, open a
   terminal inside the extracted folder containing `docker-compose.yml`.

3. Start the app from that folder:

   ```sh
   docker compose up --build -d
   ```

4. Open **http://localhost:8080** on that computer. Use `localhost` consistently;
   `127.0.0.1` has separate browser storage. You do not need to install Python,
   Node, CUDA or any API key, and you do not need to create a `.env` file.
5. The screen/typed workflow should work while speech prepares. First startup
   downloads about **1.62 GB** of recognition weights and **93.4 MB** of voice
   files, in addition to the Docker image. Leave sufficient disk space and allow
   the downloads to finish. Wait for recognition and voice to report **ready**
   in **Voice & connection status** before testing speech. Local CPU recognition
   can be slower than the website.

The default question has one question, so **next question** opens final review.
To test actual question-to-question movement, use Teacher to create an assignment
with two fictional questions and open its **writing link** in the same local app.

### Useful commands

Run these from the same repository folder:

```sh
docker compose ps
docker compose logs --tail 100 web speech
docker compose down
```

The last command stops the local app. Start it again with
`docker compose up --build -d`; ordinary stop/restart keeps saved data and models.
Do not add `-v` to `down` when you want to keep them. Do not run cleanup/reset
commands before capturing a bug. Review logs before attaching them to an issue.

If port 8080 is already used, open a new PowerShell terminal in the repository and
choose another port:

```powershell
$env:APNI_PORT = '8082'
docker compose up --build -d
```

Then use `http://localhost:8082` in that terminal's setup. A plain HTTP LAN address
on a phone does not provide secure microphone access; use the public HTTPS site
for phone testing instead. See [configuration](../README.md#configuration) if the
computer needs the lighter recognition profile.

## 5. Report a bug so someone else can reproduce it

Open **[Issues → New issue](https://github.com/itikelabhaskar/apnikalam/issues/new/choose)**
and choose **Bug report**. One issue per distinct problem is easiest to track.

Include:

- Website or local Docker, browser/version, device/OS, language, screen-reader
  and read-back settings.
- The exact steps, what you expected, and what happened instead.
- For speech, the words you actually said and the text the app recognized. Note
  whether you pressed Finish or waited, and approximately how long it took.
- A screenshot or short recording if helpful, whether it repeats, and any useful
  error text. Use fictional content; do not attach credentials or private data.
- For local bugs, the commit from `git rev-parse --short HEAD` if using Git.
  For website bugs, record the URL and test time because the deployment may differ.

Prioritize lost/changed work, unintended approval, commands saved as answers,
recording that continues after Stop, unusable playback and inaccessible controls.
Then report spelling/recognition errors, confusing prompts and layout polish.

## 6. If you fix code

Create a branch such as `fix/question-playback`, follow
[CONTRIBUTING.md](../CONTRIBUTING.md), and run the relevant
[checks](testing.md). Open a pull request against **`feat/guided-writing`** and
include reproduction steps and actual verification. Check your local Git author
name/email before committing; use your own identity. Avoid pushing directly to the
shared working branch.

GitHub pushes do not deploy the website. Website-only provider/storage fixes and
production deployment require the owner's separate hosting setup. Report those
issues here; no production key or Vercel access is needed just to test the site.
