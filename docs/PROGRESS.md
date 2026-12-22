# Progress

Read this and `FEATURES.csv` first when continuing.

## Done
- Data model for all modules, resource registry, permissions, workflow, audit, automation, notifications, letters, imports, exports, reports, connectors.
- Attendance, leave, payroll, statutory, settlement engines. The ten required cases pass (`backend/tests/test_ten_cases.py`).
- System setup command: roles, rules, templates, workflows, automation.

## Next
1. Sign-in, platform, kiosk, AI, careers and analytics endpoints; full URL list.
2. Demo data, permission tests, AI tests.
3. Web app, browser tests, screenshots.
4. Containers, CI, guides.

## Run the backend
```
cd backend && export DEBUG=1
python manage.py migrate && python manage.py migrate --database practice
python manage.py setup_system
pytest -n 4
```
