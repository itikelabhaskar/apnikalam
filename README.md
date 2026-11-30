# Apni Kalam — hosted practice adapter

This local repository is intentionally separate from the GitHub submission source.
Do not add a GitHub remote or push this hosting adapter. Future Gemini Live code
and service credentials belong here, outside the submitted Docker repository.

The application/domain source is copied from the submission release. Local model
dependencies are excluded from deployment. The hosted recorder streams audio to
Google Live, then passes finalized words through the existing intent, editing,
review and separate Send flow. Natural Google speech reads questions and answers;
screen-reader output is also available. Typed writing, frozen receipts, separate
teacher notes and class CSV work independently of model access.

## Runtime

Vercel runs `app:app` using Python3.12. A random browser capability is established
through an atomic IndexedDB transaction and an explicit same-origin session
endpoint. Static/navigation responses never replace that cookie. Each browser has
its own private Blob-backed SQLite image; no local classroom data is uploaded.
The teacher view is for the same browser's practice copies, not a school account.

Every stateful request restores an isolated temporary SQLite database. Successful
responses are buffered until the compressed snapshot is durably written using a
matching strong ETag. SQLite backup includes committed WAL data. Storage failures
return a recoverable error, never a false save. Writes aren't blindly retried;
the existing operation IDs recover lost acknowledgements. Images are capped at
2MiB uncompressed; ordinary requests at128KiB and finalized voice requests at4MiB.
Microphone WAVs are retained in the browser outbox, not the database snapshot.
This is bounded fictional practice hosting.

The Blob transport mirrors the official `@vercel/blob`2.9.0 protocol v13, including
private cache bypass and conditional uploads. Reads request identity encoding:
Brotli delivery weakens HTTP ETags and cannot supply the write precondition.
Weak/missing versions fail closed. The Blob store uses the existing Hobby plan;
its quotas can pause service. No paid plan upgrade is required by this adapter.

## Hosted speech

Set `GEMINI_API_KEY` and `GEMINI_VOICE_ENABLED=1` only in ignored local environment
files or encrypted server-side Vercel environment variables. A missing key leaves
the writing screen usable with explicit speech-unavailable controls. The permanent
key never enters HTML, JavaScript, responses, URLs or stored evidence.

The backend issues one-use tokens constrained to the full setup for
`gemini-3.5-transcribe-live`, VERBATIM mode and manual activity boundaries, with
45seconds to open and90seconds to finish. No tools, SMART rewriting or alternate
model is allowed. The browser resamples PCM to16kHz and sends100ms chunks directly
over Google's WebSocket. Partial text is a preview only. After capture, the WAV is
stored before waiting for finalized text; explicit Reconnect can restream retained
dictation. Recovered menu replies and confirmations are never replayed.

Finalized text is **browser reported**, not cryptographically attested by Google.
It remains bound to its draft, purpose, nonce and turn; the ordinary domain state
machine owns repairs, review and approval. A transcript can never directly create
a teacher receipt. Literal words are not rewritten by a language model.

Cloud read-aloud uses `gemini-3.1-flash-tts-preview`, voice Sulafat. It never silently
switches to another voice. Settings also offers an explicit browser/device voice
choice with separate English/Hindi voice selection and a preview. After a cloud
failure, **Read with browser voice** selects that mode and replays the passage.
It does not call the server's cloud synthesis endpoint. Device voices may use
their own network services; installed languages, quality and availability vary.
Missing voices show an error rather than reading Hindi with an English voice.
Stop cancels queued speech; switching voice never approves text or opens a mic.
If speech fails, the exact visible text and screen-reader
path remain. Current Google pricing lists free-tier access to both models, subject
to account eligibility and quotas; this adapter makes no unlimited-free promise.
Use fictional answers: free-tier provider data handling does not make this a
validated school deployment.

Generated read-aloud is also cached privately across function restarts. The cache
has32fixed slots, each at most2MiB, and verifies a model/voice/language/text digest
before reuse. Slot collisions evict clips instead of returning another question.
Cache hits do not reserve or consume a new provider request. Raw microphone audio
does not enter this cache. A failed cache write never discards valid generated
audio. This reduces repeated question playback requests without guaranteeing
provider availability for a new passage.

Read-aloud failures show the safe server reason (for example, a voice-service
limit), keep the microphone off and allow retry. Late errors after Stop or a newer
playback are ignored. Operational provider logs include operation/category/status
only; they do not contain speech text, keys, tokens or browser identifiers.

Durable shared counters cap the project at300live sessions and600speech requests
per UTCday, with60/120per browser. Failed requests also consume reservations;
resetting a browser cannot bypass the project ceiling. These practice limits are
separate from Google's own rate limits. A quota failure is explicit and never
triggers a paid model fallback or automatic retry loop.

References: [Live transcription](https://aistudio.google.com/docs/live-api/live-transcribe),
[wire token setup](https://aistudio.google.com/api-reference/live#AuthToken),
[pricing](https://aistudio.google.com/docs/pricing).

## Deployment

The linked Vercel project is `apnikalam`; production is
https://apnikalam.vercel.app/. Use the authenticated CLI:

```powershell
npx --yes vercel@68.0.0 deploy --yes --prod --scope bhaskars-projects-edd74ef4
```

The Vercel project is connected to the private GitHub submission repository, but
its project-level ignored-build command is `exit 0`. Git pushes therefore do not
replace this adapter. The local `vercel.json` overrides that with `exit 1` for
intentional CLI deployments. Do not deploy with `--public` source browsing.

`.env.local`, `.vercel/`, tests, local databases and node_modules are excluded from
uploads. The Blob token is server-side. Future provider keys must stay server-side;
browser JavaScript is publicly downloadable even with a private GitHub repository.

## Checks

Run adapter/domain and browser checks in an isolated environment:

```sh
python -m pytest -p no:cacheprovider tests -q
node tests/live-transcription.mjs
node tests/playback-errors.mjs
```

Tests cover session initialization, delayed navigation, simultaneous writes,
restart persistence, lost acknowledgements, corruption/limits, exact receipts,
notes/export, cross-browser isolation, unavailable speech, finalized-only
transcripts, delayed-token Stop, cancellation, command routing and reconnect after
a failed final response. Controlled WebSocket tests are explicitly separate from
real provider probes. Production routing and strong-ETag behavior are exercised
against the actual deployment.

No human speech, pronunciation quality or physical assistive-technology claim is
made by this release. Synthetic engineering probes are not pupil validation.
