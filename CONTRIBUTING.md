# Contributing

Keep changes small, named for the behavior they change, and covered by an
appropriate check. Commit subjects should describe the change in plain language.
Keep related changes together and use clear, imperative commit subjects.

`main` is the default release branch. Create a focused branch for each change and
open pull requests against `main` after running the relevant checks.

## File placement

- Runtime Python belongs in `server/`; browser code in `web/`.
- Tests belong in `tests/`; fixtures must be synthetic or explicitly licensed.
- Explanations belong in `docs/`, using lowercase kebab-case filenames.
- Training tools stay in `training/` and must not become startup dependencies.
- Downloads, checkpoints, recordings, databases, logs and test output stay outside Git.

Do not commit credentials, browser profiles, private classroom data, personal
emails, internal judging notes, conversation transcripts or coordination files.
Retain required third-party notices. Use clear names that describe responsibilities.

## Code and verification

Python targets 3.11 with Ruff formatting. Browser modules use two-space indentation
and Prettier. Keep the server authoritative for content changes, approval nonces,
selection offsets and receipt snapshots. Presentation changes must not rewrite
user text or infer approval from playback alone.

Run the checks in `docs/testing.md` that cover the changed behavior. Treat scripted
recognition and generated audio as engineering fixtures, not human validation.
Record actual failures and limits. Preserve original model/data sources and do not
use test outputs to select weights or decoder settings.

Install the optional formatter with `npm ci --ignore-scripts`, then run
`npm run format:check` and `npm run test:audio`. The application does not need Node
or npm to start in Docker. Keep experiment outputs in `training/runs/` (ignored)
or outside this repository.
