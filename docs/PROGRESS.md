# Progress

Read this and `FEATURES.csv` first when continuing.

## Done
All 32 modules, shared services, AI, careers site, connectors, shared phone, gate cameras (RTSP), demo data, containers, backup and restore, CI and documents. Every row of `FEATURES.csv` is done with a passing test, or finished and waiting for an outside account.

## Open
- The code is public at <https://github.com/SIWNUS/kurinji>. All rights are reserved, see `LICENSE`.
- Items in `NEEDS_FROM_OWNER.md`, above all the check by a payroll professional.

## Hiring checks
Built: resume check with score, link checks, form against resume, interview answers, boards on the job page, plan, budget and interview rules. Not tried with a real AI key, a real job board or a real applicant. See `talent/screening.py`, `talent/links.py` and `DECISIONS.md`.

## Demo
Built in: one command, one-press sign-in, a guided story and data that stays up to date. See `DEMO.md`. The story is `backend/seed/story.py`.

## Run
`docker compose up --build`, then <http://localhost:8080>. See the README for development and tests.

## Working rules
- After changing models, permissions, statutory rules or help texts: `python manage.py make_docs`.
- After changing tests or features: run pytest with `--junitxml` and then `scripts/features.py`. The map from features to tests is `scripts/feature_map.txt`.
- One line in `DECISIONS.md` for each choice the blueprint leaves open.
