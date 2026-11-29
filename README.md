# Apni Kalam — hosted practice adapter

This local repository is intentionally separate from the GitHub submission source.
Do not add a GitHub remote or push this hosting adapter. Future Gemini Live code
and service credentials belong here, outside the submitted Docker repository.

The verified application/domain source is copied from the submission release;
the shared recovery-cache correction is also included. Local speech implementation
and model dependencies are excluded from deployment. The public site currently
supports typed writing, exact repair, review, frozen receipts, separate teacher
notes and class CSV. Online speech is explicitly unconfigured, with screen-reader
output available and the microphone/voice-preview controls disabled.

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
2MiB uncompressed; requests at128KiB. This is bounded practice hosting.

The Blob transport mirrors the official `@vercel/blob`2.9.0 protocol v13, including
private cache bypass and conditional uploads. Reads request identity encoding:
Brotli delivery weakens HTTP ETags and cannot supply the write precondition.
Weak/missing versions fail closed. The Blob store uses the existing Hobby plan;
its quotas can pause service. No paid plan or model API key is configured here.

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
PYTHONPATH=. pytest -p no:cacheprovider tests -q
```

Tests cover session initialization, delayed navigation, simultaneous writes,
restart persistence, lost acknowledgements, corruption/limits, exact receipts,
notes/export, cross-browser isolation and unavailable speech. Production routing
and strong-ETag behavior were also exercised against the actual deployment.

No human speech, voice intelligibility or physical assistive-technology claim is
made by this release. Connect and verify the speech API separately before treating
this link as a working voice demonstration.
