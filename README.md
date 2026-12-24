# Kurinji HRMS

One system for people, time, pay, hiring, growth and exits, made for an Indian group with several companies, plants and project sites. All 32 modules of the blueprint are in one release.

Django, PostgreSQL and Celery on the server; React and TypeScript in the browser, installable on a phone.

![The HR Command Centre, with the guided demo open](docs/images/command-centre.png)

## See it in ten minutes

```
docker compose --env-file demo.env up --build
```

Open <http://localhost:8080> and press **Start the guided demo**. Nobody types a password: it signs you in as an employee, a manager, payroll and six others in turn, says what to show, and opens the right screen. The company and its 300 people are invented. [How to give the demo](docs/DEMO.md).

| | |
|---|---|
| ![Attendance register of a team](docs/images/team.png) | ![Payslip that explains each amount](docs/images/payslip.png) |
| ![Payroll run with its steps](docs/images/payroll.png) | ![Hiring board](docs/images/hiring.png) |

## Start it

You need Docker with Compose.

```
docker compose up --build
```

Open <http://localhost:8080>. The first screen asks for a **setup code**: `docker compose logs setup` shows it. Then either

- **Look around with demo data**: an invented group with about 300 people and a year of records (ready in one to two minutes), or
- **Set up my company**: create the first account and start empty. See the [Excel migration guide](docs/EXCEL_MIGRATION.md).

The demo screen shows one password for all demo accounts, once:

`demo.employee` `demo.manager` `demo.recruiter` `demo.hr_exec` `demo.payroll` `demo.payroll2` (second payroll person, who approves) `demo.hr_head` `demo.management` `demo.site_supervisor` `demo.sysadmin` `demo.candidate`

To load it without the screen: `DEMO_DATA=1 DEMO_PASSWORD=choose-one docker compose up --build`

## Develop

Python 3.13, Node 22, PostgreSQL 16 with pgvector. PDF letters need Pango; reading scans needs Tesseract (`backend/Dockerfile` lists the packages).

```
createdb hrms && createdb hrms_practice
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
export DEBUG=1 POSTGRES_USER=... POSTGRES_PASSWORD=...
python manage.py migrate && python manage.py migrate --database practice
python manage.py setup_system && python manage.py seed_demo && python manage.py seed_demo --practice --size 90
python manage.py runserver            # API on 8000
cd ../frontend && npm ci && npm run dev   # web on 5173
```

With `DEBUG=1` and no Redis, background work runs at once, and mail is printed in the server's window.

| Check | Command |
|---|---|
| Server tests | `cd backend && pytest -n 4` |
| Server style and types | `ruff check . && mypy .` |
| Web tests, style, build | `cd frontend && npm test && npm run lint && npm run build` |
| Browser tests, one per role and three journeys | `scripts/e2e.sh` |
| Feature list against test results | `pytest -n 4 --junitxml=/tmp/j.xml && python ../scripts/features.py /tmp/j.xml` |
| Reference documents | `python manage.py make_docs` |

## Read next

| Document | For |
|---|---|
| [Blueprint v2](docs/BLUEPRINT_V2.md) | What the product does and the rules it follows |
| [Feature list](docs/FEATURES.csv) | Every feature with screen, API, roles, status and test |
| [Architecture](docs/ARCHITECTURE.md) and [data dictionary](docs/DATA_DICTIONARY.md) | Developers |
| [Approval matrix](docs/APPROVAL_MATRIX.md) | HR, approvers, auditors |
| [Menus](docs/MENUS.md) | Everybody |
| [Permission matrix](docs/PERMISSION_MATRIX.md) | Administrators, auditors |
| [Demo](docs/DEMO.md) | Whoever shows the product |
| [Deployment](docs/DEPLOYMENT.md) | Whoever runs the server |
| [Admin guide](docs/ADMIN_GUIDE.md), [user guides](docs/user-guides/README.md) | Users |
| [Excel migration](docs/EXCEL_MIGRATION.md) | Moving from spreadsheets |
| [Integrations](docs/INTEGRATIONS.md) | Job boards, devices, accounting, AI |
| [Statutory values to check](docs/STATUTORY_VALUES.md) | Payroll professional |
| [Acceptance checklist](docs/UAT_CHECKLIST.md) | HR, before going live |
| [Needed from the owner](docs/NEEDS_FROM_OWNER.md), [decisions](docs/DECISIONS.md), [progress](docs/PROGRESS.md) | The owner, the next developer |

The API reference is made from the code: `/api/docs/` when signed in, or `python manage.py spectacular --file openapi.yml`.

## Before real use

Every statutory value still needs a payroll professional. Until each one has a name under “verified by”, payroll runs show a warning. All companies and people in the demo data are invented.

## Licence

All rights reserved. The code can be read here, but using it needs written permission. See [LICENSE](LICENSE). The models and packages by others keep their own licences.
