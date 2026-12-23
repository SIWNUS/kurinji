# Architecture

## Shape

```mermaid
flowchart LR
  P[Phone or computer<br>React app, works offline for punches] --> W[nginx<br>app files, one address]
  K[Shared site phone] --> W
  C[Candidates, job boards] --> W
  W --> A[Django API<br>and careers pages]
  A --> D[(PostgreSQL<br>live + practice)]
  A --> R[(Redis)]
  R --> Q[Celery worker]
  B[Celery beat] --> R
  Q --> D
  A --> F[(Private files)]
  Q --> X[Mail, push, job boards,<br>accounting, AI provider]
```

A modular monolith: one deployable, one Django app per domain, one shared platform layer. A module does not build its own permissions, approvals, audit, notifications, imports, exports or reports.

| App | Holds |
|---|---|
| `core` | Users, roles, permissions, workflow, audit, automation, notifications, documents, letters, import, export, reports, connectors, help |
| `org` | Groups, companies, sites, departments, grades, holidays, positions, manpower plan |
| `people` | Employees, movements, contracts, assets, family, documents |
| `talent` | Requisition to joining, careers site |
| `workforce` | Shifts, roster, punches, attendance, leave, shared phone, faces, gate cameras |
| `payroll` | Pay structure, runs, statutory rules, loans, claims, benefits |
| `contractors`, `performance`, `relations`, `engagement`, `separation`, `policies`, `analytics` | As named. `performance` also holds learning, skills and succession |
| `ai` | Keys, providers, search over documents, assistant, summaries, reading scans, checks |

## The registry

`core/resources.py` holds one `Resource` per kind of record: model, module, label, fields, sensitive fields, who may do what, actions, and how it is imported. From it come the API (`/api/r/<key>/`), the lists and forms in the browser, exports, imports, reports, search, history and the permission screen. Adding a kind of record means a model, a `Resource`, a menu entry, a help text and a test. Screens with their own logic (payroll run, roster, kiosk, dashboards) have their own views on the same access layer.

## Access

`Access.of(user)` in `core/access.py` is the only place that decides. Each permission is *role + kind of record + action + reach* (own, team, site, assigned, all). It is applied as a database filter, so a record out of reach answers 404, not 403. Sensitive fields need a class (salary, bank, identity, private, medical) as well. Exports, reports, search, files, notifications and the assistant's tools use the same object. Models marked `RESTRICTED` (grievances, disciplinary cases) are left out of dashboards, search, reports and AI altogether, and even the system administrator cannot be granted them.

## Rules that the code keeps

- **Nothing effective-dated is overwritten.** Movements, salaries, shift assignments and statutory rules add a row with its own dates.
- **A locked payslip never changes.** Later corrections become arrears (`payroll/arrears.py`).
- **No statutory number in code.** `payroll/rules.py` reads `StatutoryRule` for the date and place; if none exists, the run stops with a message.
- **Money is `Decimal`**; times are UTC, and attendance days use the site's time zone.
- **Audit is append-only.** A database trigger refuses changes, and sensitive values are masked before they are stored.
- **Nobody approves their own request.** The workflow engine skips the requester, people who left and people who are away, then goes to the delegate or next in line.
- **Practice data is a separate database.** `core/db.py` sends every query of a person in practice mode there; mail, connectors and push are off.

## Payroll

`payroll/engine.py` computes one person from inputs and rules without touching the database. `process.py` gathers inputs in bulk, runs the engine and saves a line with its working for each component, so each payslip line can show how it was reached. A run may be repeated until it is locked. Steps: collect, simulate, exceptions and variance, verify, approve (by somebody else), lock, bank file, payslips, journal.

## AI

Everything works without a key. `ai/providers.py` has one interface with Anthropic, OpenAI, Google and OpenAI-compatible adapters. `ai/service.py` checks the limit, removes ID numbers, bank details, phones and addresses, and wraps documents as data. Search filters chunks by role, company and site **before** ranking. The assistant only has the tools in `ai/chat.py`; it prepares requests and people send them. No model name is written in the code.

## Background work

Hourly: escalation of approvals and tickets. Daily shortly after midnight: attendance of the day before, leave credit and expiry, dated changes, reminders, scheduled reports, retention. Every five minutes: connector retries. Each job may run twice without harm.

## Tests

`backend/tests/test_ten_cases.py` holds the ten hard cases with figures worked out by hand. `test_permissions.py` tries every role against every address, also with other people's IDs. `test_ai.py` uses a made-up provider. `frontend/e2e` has a browser test per role and three journeys.
