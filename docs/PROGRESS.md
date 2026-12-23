# Progress

Read this and `FEATURES.csv` first when continuing.

## Done
All 32 modules, shared services, AI, careers site, connectors, shared phone, gate cameras (RTSP), demo data, containers, backup and restore, CI and documents. Every row of `FEATURES.csv` is done with a passing test, or finished and waiting for an outside account.

## Open
- Push to a public GitHub repository `hrms-platform` (the owner asked for public). Before that, the owner should choose a licence and confirm the licence of `backend/models_onnx/MiniFASNetV2.onnx`; CI has not run on GitHub yet.
- Items in `NEEDS_FROM_OWNER.md`, above all the check by a payroll professional.

## Run
`docker compose up --build`, then <http://localhost:8080>. See the README for development and tests.

## Working rules
- After changing models, permissions, statutory rules or help texts: `python manage.py make_docs`.
- After changing tests or features: run pytest with `--junitxml` and then `scripts/features.py`. The map from features to tests is `scripts/feature_map.txt`.
- One line in `DECISIONS.md` for each choice the blueprint leaves open.
