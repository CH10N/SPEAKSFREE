# CLAUDE.md

Live Dutch subtitles for a nearly deaf grandma: one wireless mic per speaker (DJI Mic 3), each speaker in their own colour on a tablet. Runs on a Windows PC with an NVIDIA GPU. Possible commercial product later (goal: as much revenue as possible), so keep decisions traceable.

## Hard rules

- **Dutch only.** Everything the user or grandma sees (tablet page, laptop start page, settings, messages, `HANDLEIDING.md`, `docs/`) is in Dutch. Never translate speech. Code, comments, commit messages may be Dutch or English; follow the file you are editing.
- **Local first.** Audio stays on the PC by default. Cloud engines (e.g. Deepgram) only run when named explicitly (`config/cloud.json`) and must never become the default without a logged decision.
- **Log every decision** in `docs/BESLISSINGEN.md` (Dutch): add the next number (B30, B31, …) under "Nieuwe beslissingen" with date, options, choice, why, measurements, open. Update the overview table too.
- **No merge or push to `main` with failing tests.** Run the tests before every commit. CI must be green.
- **Christmas MVP (until 26-12-2026) comes first.** No risky refactors; see `docs/KERST-MVP.md`.
- Never commit models, recordings or keys (see `.gitignore`). Recordings may contain private voices.

## Layout

- `prototypes/stt-benchmark/` is the app. `src/` Python, `web/` tablet and start pages, `scripts/` PowerShell launchers (`run-dji-live.ps1 -Tablet` is the live app), `tests/` pytest, `config/` model and cloud config.
- `docs/` decision log and plans (Dutch).

## Tests

```
cd prototypes/stt-benchmark
python -m venv .venv && .venv\Scripts\activate   # Python 3.11
pip install -r requirements.txt
python -m pytest -q
```

Tests must not need a GPU, mics, models or network. Hardware tests are manual and written down in `docs/`.

## CI/CD

- **CI** (`.github/workflows/ci.yml`): runs the tests on Ubuntu, Python 3.11, on every push and pull request. The job is called `tests`; make it a required check on `main`.
- **CD**: none. It is a local Windows app, nothing to deploy. Pushing a tag `vX.Y.Z` builds a source zip and attaches it to a GitHub release (`release.yml`). Models are downloaded by `scripts/setup-models.ps1`, not shipped.
- Work on a branch, open a PR, merge when `tests` is green.

## Licence

The original SPEAKSFREE code (first commits, Nov 2026) has no licence file and belongs to its author. Commercial use needs the written agreement in `docs/LICENTIE-AFSPRAAK.md` to be signed. Check model and dataset licences (Whisper, WeSpeaker, FLEURS) before selling.
