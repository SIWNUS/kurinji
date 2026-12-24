# Data dictionary

<!-- Made by `python manage.py make_docs`. Change the code, not this file. -->


Every table has `id`; almost all have `created_at`, `updated_at` and `created_by`, left out below. Times are stored in UTC. Money is an exact decimal. “Encrypted” columns can only be read with `FIELD_ENCRYPTION_KEYS`. One diagram per part of the system; a box from another part shows only its name.

## Core

```mermaid
erDiagram
  Employee |o--o| User : employee
  Candidate |o--o| User : candidate
  Role ||--o{ RolePermission : role
  User ||--o{ UserRole : user
  Role ||--o{ UserRole : role
  User ||--o{ UserSession : user
  User |o--o{ AuditLog : user
  Company |o--o{ WorkflowDefinition : company
  WorkflowDefinition ||--o{ WorkflowStep : definition
  Role |o--o{ WorkflowStep : role
  User |o--o{ WorkflowStep : person
  Role |o--o{ WorkflowStep : escalate_to
  WorkflowDefinition |o--o{ WorkflowInstance : definition
  User |o--o{ WorkflowInstance : requester
  Employee |o--o{ WorkflowInstance : subject
  WorkflowInstance ||--o{ WorkflowTask : instance
  WorkflowStep |o--o{ WorkflowTask : step
  User |o--o{ WorkflowTask : acted_by
  User |o--o{ WorkflowTask : on_behalf_of
  User ||--o{ Delegation : delegator
  User ||--o{ Delegation : delegate
  User ||--o{ Notification : user
  User ||--o{ PushSubscription : user
  AutomationRule ||--o{ AutomationRun : rule
  Employee |o--o{ Document : employee
  Company |o--o{ LetterTemplate : company
  LetterTemplate ||--o{ Letter : template
  Employee |o--o{ Letter : employee
  Candidate |o--o{ Letter : candidate
  User |o--o{ Letter : signed_by
  Document |o--o{ Letter : signed_copy
  User |o--o{ ReportDefinition : owner
  ReportDefinition ||--o{ ReportSchedule : report
  User ||--o{ ReportSchedule : recipient
  CustomForm ||--o{ FormSubmission : form
  Employee ||--o{ FormSubmission : employee
  Employee |o--o{ Checklist : employee
  Candidate |o--o{ Checklist : candidate
  Checklist ||--o{ ChecklistItem : checklist
  User |o--o{ ChecklistItem : assignee
  Document |o--o{ ChecklistItem : document
  User |o--o{ ChecklistItem : done_by
  Connector ||--o{ ConnectorLog : connector
  Role |o--o{ Guide : role
  User ||--o{ SetupTask : user
  User |o--o{ MonitoringParameter : owner
  User |o--o{ MonitoringParameter : escalate_to
  Employee ||--o{ DataRequest : employee
```

### User

Table `core_user`, address `/api/r/users/`. Signs in with an email address or, for workers without one, an employee code.

| Field | Type | Required | Notes |
|---|---|---|---|
| `password` | char (128) | yes |  |
| `last_login` | datetime |  |  |
| `username` | char (150) | yes |  |
| `email` | char (254) |  |  |
| `full_name` | char (150) | yes |  |
| `is_active` | boolean |  |  |
| `language` | char (5) |  | One of: en, ta, hi |
| `employee` | link to Employee |  |  |
| `candidate` | link to Candidate |  |  |
| `must_change_password` | boolean |  |  |
| `mfa_secret` | encrypted text |  |  |
| `mfa_enabled` | boolean |  |  |
| `oidc_subject` | char (255) |  |  |
| `preferences` | json |  |  |

### Role

Table `core_role`, address `/api/r/roles/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `key` | slug (50) | yes |  |
| `name` | char (80) | yes |  |
| `description` | text |  |  |
| `is_system` | boolean |  |  |

### RolePermission

Table `core_rolepermission`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `role` | link to Role | yes |  |
| `resource` | char (80) | yes |  |
| `action` | char (20) | yes |  |
| `scope` | char (10) | yes | One of: own, direct, team, department, site, scope, all |

### UserRole

Table `core_userrole`, address `/api/r/user-roles/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `user` | link to User | yes |  |
| `role` | link to Role | yes |  |
| `all_companies` | boolean |  |  |
| `companies` | list of Company |  |  |
| `sites` | list of Site |  | Leave empty for every site of the chosen companies. |

### UserSession

Table `core_usersession`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `user` | link to User | yes |  |
| `session_key` | char (60) | yes |  |
| `ip` | char (45) |  |  |
| `agent` | char (300) |  |  |
| `last_seen` | datetime |  |  |
| `ended_at` | datetime |  |  |

### AuditLog

Table `core_auditlog`, address `/api/r/audit/`. Append-only. A database trigger rejects updates and deletes.

| Field | Type | Required | Notes |
|---|---|---|---|
| `at` | datetime |  |  |
| `user` | link to User |  |  |
| `action` | char (40) | yes |  |
| `model` | char (80) | yes |  |
| `object_id` | char (40) | yes |  |
| `label` | char (200) |  |  |
| `changes` | json |  |  |
| `ip` | char (45) |  |  |
| `agent` | char (200) |  |  |
| `source` | char (30) |  |  |
| `restricted` | boolean |  |  |

### WorkflowDefinition

Table `core_workflowdefinition`, address `/api/r/workflows/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `key` | char (60) | yes | The kind of request, for example leave or claim. |
| `name` | char (120) | yes |  |
| `company` | link to Company |  | Leave empty for every company. |
| `conditions` | json |  | Use this workflow only when every condition matches. |
| `priority` | positiveinteger |  | Lower numbers are tried first. |
| `active` | boolean |  |  |

### WorkflowStep

Table `core_workflowstep`, address `/api/r/workflow-steps/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `definition` | link to WorkflowDefinition | yes |  |
| `order` | positiveinteger |  |  |
| `name` | char (80) | yes |  |
| `approver_type` | char (20) | yes | One of: manager, manager2, department_head, role, person |
| `role` | link to Role |  |  |
| `person` | link to User |  |  |
| `conditions` | json |  | Skip this step unless every condition matches. |
| `sla_hours` | positiveinteger |  |  |
| `escalate_to` | link to Role |  | Who can also act once the time limit passes. Empty means the approver's manager. |

### WorkflowInstance

Table `core_workflowinstance`, address `/api/r/requests/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `key` | char (60) | yes |  |
| `definition` | link to WorkflowDefinition |  |  |
| `resource` | char (80) | yes |  |
| `object_id` | biginteger | yes |  |
| `title` | char (250) | yes |  |
| `summary` | json |  |  |
| `requester` | link to User |  |  |
| `subject` | link to Employee |  |  |
| `status` | char (20) |  | One of: pending, approved, returned, rejected, withdrawn |
| `finished_at` | datetime |  |  |
| `restricted` | boolean |  |  |

### WorkflowTask

Table `core_workflowtask`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `instance` | link to WorkflowInstance | yes |  |
| `step` | link to WorkflowStep |  |  |
| `order` | positiveinteger | yes |  |
| `name` | char (80) | yes |  |
| `status` | char (20) |  | One of: waiting, open, approved, returned, rejected, skipped |
| `note` | char (300) |  | Why it went to these people, for example a manager who has left. |
| `due_at` | datetime |  |  |
| `escalated_at` | datetime |  |  |
| `acted_by` | link to User |  |  |
| `on_behalf_of` | link to User |  |  |
| `acted_at` | datetime |  |  |
| `comment` | text |  |  |
| `candidates` | list of User | yes |  |

### Delegation

Table `core_delegation`, address `/api/r/delegations/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `delegator` | link to User | yes |  |
| `delegate` | link to User | yes |  |
| `start` | date | yes |  |
| `end` | date | yes |  |
| `workflow_keys` | json |  | Leave empty for every kind of request. |
| `reason` | char (200) |  |  |
| `active` | boolean |  |  |

### Notification

Table `core_notification`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `user` | link to User | yes |  |
| `title` | char (200) | yes |  |
| `body` | text |  |  |
| `url` | char (300) |  |  |
| `category` | char (40) |  |  |
| `read_at` | datetime |  |  |
| `channels` | json |  |  |

### PushSubscription

Table `core_pushsubscription`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `user` | link to User | yes |  |
| `endpoint` | text | yes |  |
| `keys` | json | yes |  |

### AutomationRule

Table `core_automationrule`, address `/api/r/automation-rules/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `key` | slug (80) | yes |  |
| `name` | char (150) | yes |  |
| `trigger` | char (60) | yes |  |
| `offset_days` | integer |  | For date triggers: days before the date. Negative means days after it. |
| `repeat_days` | positiveinteger |  | Repeat every so many days until it is dealt with. 0 means once. |
| `conditions` | json |  |  |
| `action` | char (60) | yes |  |
| `recipients` | json |  |  |
| `subject` | char (200) |  |  |
| `message` | text |  |  |
| `escalate_after_days` | positiveinteger |  |  |
| `escalate_to` | json |  |  |
| `active` | boolean |  |  |

### AutomationRun

Table `core_automationrun`, address `/api/r/automation-runs/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `rule` | link to AutomationRule | yes |  |
| `at` | datetime |  |  |
| `model` | char (80) | yes |  |
| `object_id` | char (40) | yes |  |
| `label` | char (200) |  |  |
| `dedupe` | char (200) | yes |  |
| `ok` | boolean |  |  |
| `detail` | text |  |  |
| `escalated_at` | datetime |  |  |

### Document

Table `core_document`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (200) | yes |  |
| `file` | file (300) | yes |  |
| `content_type` | char (100) | yes |  |
| `size` | positiveinteger |  |  |
| `sha256` | char (64) | yes |  |
| `employee` | link to Employee |  |  |
| `owner_resource` | char (80) |  |  |
| `owner_id` | biginteger |  |  |
| `retain_until` | date |  |  |

### LetterTemplate

Table `core_lettertemplate`, address `/api/r/letter-templates/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `key` | slug (60) | yes |  |
| `name` | char (120) | yes |  |
| `stage` | char (40) |  |  |
| `subject` | char (200) | yes |  |
| `body` | text | yes | HTML with placeholders such as {{ employee_name }}. |
| `version` | positiveinteger |  |  |
| `active` | boolean |  |  |
| `requires_signature` | boolean |  |  |
| `company` | link to Company |  | Only for this company. Empty means every company without a template of its own. |
| `look` | json |  | Font, size and colours. |

### Letter

Table `core_letter`, address `/api/r/letters/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `template` | link to LetterTemplate | yes |  |
| `employee` | link to Employee |  |  |
| `candidate` | link to Candidate |  |  |
| `number` | char (40) | yes |  |
| `subject` | char (200) | yes |  |
| `html` | text | yes |  |
| `status` | char (20) |  | One of: draft, issued, signed, revoked |
| `issued_at` | datetime |  |  |
| `signed_by` | link to User |  |  |
| `signature_name` | char (120) |  |  |
| `signature_hash` | char (64) |  |  |
| `acknowledged_at` | datetime |  |  |
| `signed_at` | datetime |  |  |
| `signed_copy` | link to Document |  | The scan, if it was signed on paper. |
| `look` | json |  |  |
| `restricted` | boolean |  |  |

### ReportDefinition

Table `core_reportdefinition`, address `/api/r/reports/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (150) | yes |  |
| `category` | char (40) |  |  |
| `resource` | char (80) | yes |  |
| `columns` | json |  |  |
| `filters` | json |  |  |
| `group_by` | json |  |  |
| `aggregates` | json |  |  |
| `sort` | char (80) |  |  |
| `owner` | link to User |  |  |
| `shared` | boolean |  | Others see the report, but only the rows and columns they are allowed to see. |
| `is_view` | boolean |  | A saved view of a list screen. |

### ReportSchedule

Table `core_reportschedule`, address `/api/r/report-schedules/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `report` | link to ReportDefinition | yes |  |
| `recipient` | link to User | yes | The report runs with this person's permissions. |
| `frequency` | char (20) | yes | One of: daily, weekly, monthly, quarterly, yearly |
| `format` | char (5) |  | One of: xlsx, csv, pdf |
| `next_run` | date |  |  |
| `last_run` | datetime |  |  |
| `active` | boolean |  |  |

### ImportJob

Table `core_importjob`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `kind` | char (80) | yes |  |
| `filename` | char (200) | yes |  |
| `headers` | json |  |  |
| `rows` | json |  |  |
| `mapping` | json |  |  |
| `options` | json |  |  |
| `status` | char (20) |  | One of: uploaded, checked, committed, failed |
| `errors` | json |  |  |
| `result` | json |  |  |

### CustomForm

Table `core_customform`, address `/api/r/forms/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (120) | yes |  |
| `description` | text |  |  |
| `fields` | json |  | A list of questions: key, label, type, required and options. |
| `needs_approval` | boolean |  |  |
| `at_joining` | boolean |  |  |
| `applies_to` | json |  | Only for joiners who match. |
| `signature` | boolean |  |  |
| `basis` | char (250) |  | For example the law and rule that asks for it. |
| `version` | positiveinteger |  |  |
| `active` | boolean |  |  |

### FormSubmission

Table `core_formsubmission`, address `/api/r/form-submissions/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `form` | link to CustomForm | yes |  |
| `employee` | link to Employee | yes |  |
| `answers` | json |  |  |
| `questions` | json |  | The questions as they were when it was filled in. |
| `version` | positiveinteger |  |  |
| `signed_name` | char (120) |  |  |
| `signed_at` | datetime |  |  |

### Checklist

Table `core_checklist`, address `/api/r/checklists/`. A set of tasks for people in several departments: onboarding, exit clearance, handover.

| Field | Type | Required | Notes |
|---|---|---|---|
| `kind` | char (30) | yes | One of: pre_joining, onboarding, exit_clearance, handover, other |
| `title` | char (200) | yes |  |
| `employee` | link to Employee |  |  |
| `candidate` | link to Candidate |  |  |
| `due` | date |  |  |
| `completed_at` | datetime |  |  |

### ChecklistTemplateItem

Table `core_checklisttemplateitem`, address `/api/r/checklist-templates/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `kind` | char (30) | yes | One of: pre_joining, onboarding, exit_clearance, handover, other |
| `title` | char (200) | yes |  |
| `department` | char (30) | yes | One of: hr, it, admin, ehs, finance, stores, manager, employee, candidate |
| `due_offset` | integer |  | Days after the start date. |
| `mandatory` | boolean |  |  |
| `applies_to` | json |  | Conditions on the employee. |
| `order` | positiveinteger |  |  |
| `active` | boolean |  |  |

### ChecklistItem

Table `core_checklistitem`, address `/api/r/checklist-items/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `checklist` | link to Checklist | yes |  |
| `title` | char (200) | yes |  |
| `department` | char (30) | yes | One of: hr, it, admin, ehs, finance, stores, manager, employee, candidate |
| `assignee` | link to User |  |  |
| `due` | date |  |  |
| `mandatory` | boolean |  |  |
| `status` | char (20) |  | One of: open, done, not_applicable |
| `recovery_amount` | decimal (12,2) |  | Dues to recover, for exit clearance. |
| `remarks` | text |  |  |
| `document` | link to Document |  |  |
| `done_by` | link to User |  |  |
| `done_at` | datetime |  |  |

### Setting

Table `core_setting`, address `/api/r/settings/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `key` | slug (80) | yes |  |
| `value` | json |  |  |
| `description` | char (300) |  |  |

### Connector

Table `core_connector`, address `/api/r/connectors/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `kind` | char (40) | yes |  |
| `name` | char (100) | yes |  |
| `config` | json |  |  |
| `secret` | encrypted text |  |  |
| `enabled` | boolean |  |  |
| `status` | char (20) |  | One of: not_connected, connected, error |
| `last_checked` | datetime |  |  |
| `last_error` | text |  |  |

### ConnectorLog

Table `core_connectorlog`, address `/api/r/connector-logs/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `connector` | link to Connector | yes |  |
| `at` | datetime |  |  |
| `direction` | char (5) |  | One of: out, in |
| `operation` | char (60) | yes |  |
| `payload` | json |  |  |
| `response` | text |  |  |
| `status` | char (20) | yes | One of: ok, failed, retrying, given_up |
| `attempts` | positiveinteger |  |  |
| `next_retry` | datetime |  |  |

### Guide

Table `core_guide`, address `/api/r/guides/`. The help panel for one screen, editable without code. Also indexed for the chatbot.

| Field | Type | Required | Notes |
|---|---|---|---|
| `screen` | char (100) | yes |  |
| `role` | link to Role |  | Leave empty for every role. |
| `title` | char (150) | yes |  |
| `purpose` | text | yes |  |
| `steps` | json |  |  |
| `mistakes` | json |  |  |
| `highlights` | json |  | Show me: a list of control names and what to say about each. |
| `keywords` | char (300) |  |  |
| `published` | boolean |  |  |

### SetupTask

Table `core_setuptask`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `user` | link to User | yes |  |
| `key` | char (60) | yes |  |
| `done_at` | datetime |  |  |

### MonitoringParameter

Table `core_monitoringparameter`, address `/api/r/monitoring/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (150) | yes |  |
| `kpi` | char (60) |  |  |
| `frequency` | char (30) | yes | One of: daily, weekly, monthly, quarterly, half_yearly, annual |
| `owner` | link to User |  |  |
| `escalate_to` | link to User |  |  |
| `target` | decimal (12,2) |  |  |
| `higher_is_better` | boolean |  |  |
| `actual` | decimal (14,2) |  |  |
| `measured_at` | datetime |  |  |
| `due_date` | date |  |  |
| `status` | char (20) |  | One of: not_measured, on_target, below_target, overdue |
| `escalated_at` | datetime |  |  |
| `active` | boolean |  |  |

### DataRequest

Table `core_datarequest`, address `/api/r/data-requests/`. Requests under India's data protection law: access, correction, erasure.

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `kind` | char (20) | yes | One of: export, correction, erasure, withdraw_consent |
| `detail` | text |  |  |
| `status` | char (20) |  | One of: open, completed, declined |
| `outcome` | text |  |  |
| `due` | date |  |  |

### RetentionRule

Table `core_retentionrule`, address `/api/r/retention-rules/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (120) | yes |  |
| `target` | char (40) | yes | One of: documents_of_leavers, rejected_candidates, attendance_photos, face_templates_of_leavers, notifications |
| `keep_months` | positiveinteger |  |  |
| `legal_basis` | char (250) |  |  |
| `active` | boolean |  | Nothing is deleted until you turn this on. |
| `last_run` | datetime |  |  |
| `last_count` | positiveinteger |  |  |

## Org

```mermaid
erDiagram
  Group |o--o{ Company : group
  State |o--o{ Company : state
  Company ||--o{ BusinessUnit : company
  Company ||--o{ Site : company
  State ||--o{ Site : state
  Region |o--o{ Site : region
  Department |o--o{ Department : parent
  Employee |o--o{ Department : head
  Band |o--o{ Grade : band
  Grade |o--o{ Designation : grade
  Company ||--o{ Position : company
  Site |o--o{ Position : site
  Department ||--o{ Position : department
  Designation ||--o{ Position : designation
  Company ||--o{ CostCentre : company
  Company ||--o{ ProfitCentre : company
  Company ||--o{ Project : company
  Site |o--o{ Project : site
  Company |o--o{ HolidayCalendar : company
  State |o--o{ HolidayCalendar : state
  Site |o--o{ HolidayCalendar : site
  HolidayCalendar ||--o{ Holiday : calendar
  Company ||--o{ HeadcountPlan : company
  Site ||--o{ HeadcountPlan : site
  Department ||--o{ HeadcountPlan : department
  Designation ||--o{ HeadcountPlan : designation
```

### Group

Table `org_group`, address `/api/r/groups/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |

### Company

Table `org_company`, address `/api/r/companies/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `group` | link to Group |  |  |
| `legal_name` | char (200) |  |  |
| `address` | text |  |  |
| `state` | link to State |  |  |
| `pan` | char (10) |  |  |
| `tan` | char (10) |  |  |
| `pf_code` | char (30) |  |  |
| `esi_code` | char (30) |  |  |
| `lin` | char (30) |  | Printed on appointment letters. |
| `employee_code_prefix` | char (10) |  |  |
| `next_employee_number` | positiveinteger |  |  |
| `signatory_name` | char (120) |  |  |
| `signatory_title` | char (120) |  |  |

### BusinessUnit

Table `org_businessunit`, address `/api/r/business-units/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `company` | link to Company | yes |  |

### State

Table `org_state`, address `/api/r/states/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `country` | char (60) |  |  |

### Region

Table `org_region`, address `/api/r/regions/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `states` | list of State |  |  |

### Site

Table `org_site`, address `/api/r/sites/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `company` | link to Company | yes |  |
| `kind` | char (20) |  | One of: head_office, branch, plant, project_site, warehouse |
| `state` | link to State | yes |  |
| `region` | link to Region |  |  |
| `local_body` | char (80) |  | Used for professional tax where the local body sets the rate. |
| `address` | text |  |  |
| `city` | char (80) |  |  |
| `pincode` | char (10) |  |  |
| `timezone` | char (40) |  |  |
| `latitude` | decimal (9,6) |  |  |
| `longitude` | decimal (9,6) |  |  |
| `geofence_m` | positiveinteger |  | Allowed distance in metres. 0 turns the check off. |

### Department

Table `org_department`, address `/api/r/departments/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `parent` | link to Department |  |  |
| `division` | char (80) |  |  |
| `head` | link to Employee |  |  |

### Band

Table `org_band`, address `/api/r/bands/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `level` | positiveinteger |  |  |

### Grade

Table `org_grade`, address `/api/r/grades/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `band` | link to Band |  |  |
| `level` | positiveinteger |  |  |
| `notice_days` | positiveinteger |  |  |
| `probation_months` | positiveinteger |  |  |

### Designation

Table `org_designation`, address `/api/r/designations/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `grade` | link to Grade |  |  |
| `skill` | char (20) |  | Printed on appointment letters. One of: unskilled, semi_skilled, skilled, highly_skilled |

### Position

Table `org_position`, address `/api/r/positions/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `company` | link to Company | yes |  |
| `site` | link to Site |  |  |
| `department` | link to Department | yes |  |
| `designation` | link to Designation | yes |  |
| `critical` | boolean |  | Business-critical: needs a succession plan. |
| `impact` | text |  |  |

### EmployeeCategory

Table `org_employeecategory`, address `/api/r/employee-categories/`. Monthly staff, daily-wage labour, contract worker, trainee, apprentice.

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `pay_basis` | char (10) |  | One of: monthly, daily |
| `employment_type` | char (20) |  | One of: permanent, temporary, trainee, apprentice, contract, fixed_term |
| `probation_months` | positiveinteger |  | Overrides the grade's period. |

### CostCentre

Table `org_costcentre`, address `/api/r/cost-centres/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `company` | link to Company | yes |  |
| `ledger_code` | char (30) |  |  |

### ProfitCentre

Table `org_profitcentre`, address `/api/r/profit-centres/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `company` | link to Company | yes |  |

### Project

Table `org_project`, address `/api/r/projects/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `company` | link to Company | yes |  |
| `site` | link to Site |  |  |
| `start` | date |  |  |
| `end` | date |  |  |

### DocumentType

Table `org_documenttype`, address `/api/r/document-types/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `category` | char (20) |  | One of: identity, education, experience, statutory, medical, certificate, contractor, other |
| `mandatory` | boolean |  |  |
| `has_expiry` | boolean |  |  |

### HolidayCalendar

Table `org_holidaycalendar`, address `/api/r/holiday-calendars/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `active` | boolean |  |  |
| `company` | link to Company |  |  |
| `state` | link to State |  |  |
| `site` | link to Site |  |  |

### Holiday

Table `org_holiday`, address `/api/r/holidays/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `calendar` | link to HolidayCalendar | yes |  |
| `date` | date | yes |  |
| `name` | char (100) | yes |  |
| `optional` | boolean |  |  |

### HeadcountPlan

Table `org_headcountplan`, address `/api/r/headcount-plans/`. Approved manpower and budget for one year, site, department and designation.

| Field | Type | Required | Notes |
|---|---|---|---|
| `year` | char (7) | yes | Financial year, for example 2026-27. |
| `company` | link to Company | yes |  |
| `site` | link to Site | yes |  |
| `department` | link to Department | yes |  |
| `designation` | link to Designation | yes |  |
| `approved` | positiveinteger |  |  |
| `salary_budget` | decimal (14,2) |  | Yearly salary budget. |
| `recruitment_budget` | decimal (14,2) |  |  |
| `overtime_budget_hours` | decimal (8,2) |  | Monthly overtime hours. |
| `training_budget` | decimal (14,2) |  |  |
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |

## People

```mermaid
erDiagram
  Document |o--o{ Employee : photo
  Employee |o--o{ Employee : previous
  Company ||--o{ Employee : company
  Site ||--o{ Employee : site
  Department |o--o{ Employee : department
  Designation |o--o{ Employee : designation
  Grade |o--o{ Employee : grade
  EmployeeCategory ||--o{ Employee : category
  Employee |o--o{ Employee : manager
  Employee |o--o{ Employee : functional_manager
  CostCentre |o--o{ Employee : cost_centre
  Project |o--o{ Employee : project
  PayCycle |o--o{ Employee : pay_cycle
  HolidayCalendar |o--o{ Employee : holiday_calendar
  Contractor |o--o{ Employee : contractor
  Employee |o--o{ Employee : buddy
  Employee ||--o{ JobRecord : employee
  Movement |o--o{ JobRecord : movement
  Company ||--o{ JobRecord : company
  Site ||--o{ JobRecord : site
  Department |o--o{ JobRecord : department
  Designation |o--o{ JobRecord : designation
  Grade |o--o{ JobRecord : grade
  EmployeeCategory ||--o{ JobRecord : category
  Employee |o--o{ JobRecord : manager
  Employee |o--o{ JobRecord : functional_manager
  CostCentre |o--o{ JobRecord : cost_centre
  Project |o--o{ JobRecord : project
  PayCycle |o--o{ JobRecord : pay_cycle
  HolidayCalendar |o--o{ JobRecord : holiday_calendar
  Contractor |o--o{ JobRecord : contractor
  Employee ||--o{ FamilyMember : employee
  Employee ||--o{ EmergencyContact : employee
  Employee ||--o{ Education : employee
  Document |o--o{ Education : certificate
  Employee ||--o{ Experience : employee
  Document |o--o{ Experience : document
  Employee ||--o{ BankAccount : employee
  Document |o--o{ BankAccount : document
  Employee ||--o{ Nominee : employee
  Employee ||--o{ EmployeeDocument : employee
  DocumentType ||--o{ EmployeeDocument : type
  Document |o--o{ EmployeeDocument : file
  Employee ||--o{ CorrectionRequest : employee
  Document |o--o{ CorrectionRequest : document
  Employee ||--o{ Movement : employee
  Company |o--o{ Movement : new_company
  Site |o--o{ Movement : new_site
  Department |o--o{ Movement : new_department
  Designation |o--o{ Movement : new_designation
  Grade |o--o{ Movement : new_grade
  EmployeeCategory |o--o{ Movement : new_category
  Employee |o--o{ Movement : new_manager
  CostCentre |o--o{ Movement : new_cost_centre
  PayCycle |o--o{ Movement : new_pay_cycle
  Document |o--o{ Movement : document
  Employee ||--o{ ProbationReview : employee
  Employee ||--o{ Contract : employee
  LetterTemplate |o--o{ Contract : template
  Document |o--o{ Contract : signed_document
  Contract |o--o{ Contract : renewal_of
  Company |o--o{ Asset : company
  Site |o--o{ Asset : site
  Employee ||--o{ AssetAllocation : employee
  Asset ||--o{ AssetAllocation : asset
```

### Employee

Table `people_employee`, address `/api/r/employees/`. Personal data plus a snapshot of the current job. The history lives in JobRecord.

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `first_name` | char (80) | yes |  |
| `last_name` | char (80) |  |  |
| `status` | char (20) |  | One of: pre_joining, active, on_notice, separated |
| `gender` | char (20) |  | One of: female, male, other, not_stated |
| `birth_date` | date |  |  |
| `marital_status` | char (20) |  | One of: single, married, other, not_stated |
| `blood_group` | char (5) |  |  |
| `disability` | boolean |  | Used for the ESI wage limit. |
| `photo` | link to Document |  |  |
| `work_email` | char (254) |  |  |
| `personal_email` | char (254) |  |  |
| `phone` | char (20) |  |  |
| `current_address` | text |  |  |
| `permanent_address` | text |  |  |
| `joined_on` | date | yes |  |
| `group_joined_on` | date |  | Start of continuous service in the group, if earlier. |
| `left_on` | date |  |  |
| `probation_end` | date |  |  |
| `confirmed_on` | date |  |  |
| `appointed_on` | date |  | The day the appointment letter was signed. |
| `previous` | link to Employee |  | The earlier employment of a rehired person. |
| `rehire_eligible` | boolean |  |  |
| `rehire_note` | char (250) |  |  |
| `company` | link to Company | yes |  |
| `site` | link to Site | yes |  |
| `department` | link to Department |  |  |
| `designation` | link to Designation |  |  |
| `grade` | link to Grade |  |  |
| `category` | link to EmployeeCategory | yes |  |
| `manager` | link to Employee |  |  |
| `functional_manager` | link to Employee |  |  |
| `cost_centre` | link to CostCentre |  |  |
| `project` | link to Project |  |  |
| `pay_cycle` | link to PayCycle |  |  |
| `holiday_calendar` | link to HolidayCalendar |  |  |
| `contractor` | link to Contractor |  |  |
| `buddy` | link to Employee |  |  |
| `pan` | encrypted text |  |  |
| `uan` | encrypted text |  |  |
| `pf_number` | char (30) |  |  |
| `esi_number` | char (20) |  |  |
| `aadhaar_last4` | char (4) |  | Only the last four digits are stored. |
| `pf_member` | boolean |  | Already a provident fund member, so stays covered above the wage limit. |
| `pf_on_full_wages` | boolean |  | Contributes on wages above the limit by joint option. |
| `eps_member` | boolean |  |  |
| `tax_regime` | char (5) |  | One of: new, old |
| `pay_hold` | boolean |  |  |
| `search` | char (300) |  |  |

### JobRecord

Table `people_jobrecord`, address `/api/r/job-history/`. One period in one job. Never edited after the fact: a change closes this row and opens another.

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `start` | date | yes |  |
| `end` | date |  |  |
| `reason` | char (30) |  |  |
| `movement` | link to Movement |  |  |
| `company` | link to Company | yes |  |
| `site` | link to Site | yes |  |
| `department` | link to Department |  |  |
| `designation` | link to Designation |  |  |
| `grade` | link to Grade |  |  |
| `category` | link to EmployeeCategory | yes |  |
| `manager` | link to Employee |  |  |
| `functional_manager` | link to Employee |  |  |
| `cost_centre` | link to CostCentre |  |  |
| `project` | link to Project |  |  |
| `pay_cycle` | link to PayCycle |  |  |
| `holiday_calendar` | link to HolidayCalendar |  |  |
| `contractor` | link to Contractor |  |  |

### FamilyMember

Table `people_familymember`, address `/api/r/family/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `name` | char (120) | yes |  |
| `relation` | char (20) | yes | One of: spouse, child, father, mother, sibling, other |
| `birth_date` | date |  |  |
| `dependent` | boolean |  |  |
| `phone` | char (20) |  |  |

### EmergencyContact

Table `people_emergencycontact`, address `/api/r/emergency-contacts/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `name` | char (120) | yes |  |
| `relation` | char (40) | yes |  |
| `phone` | char (20) | yes |  |
| `address` | text |  |  |

### Education

Table `people_education`, address `/api/r/education/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `qualification` | char (120) | yes |  |
| `institution` | char (200) | yes |  |
| `year` | positiveinteger |  |  |
| `score` | char (30) |  |  |
| `certificate` | link to Document |  |  |

### Experience

Table `people_experience`, address `/api/r/experience/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `employer` | char (200) | yes |  |
| `designation` | char (120) | yes |  |
| `start` | date | yes |  |
| `end` | date |  |  |
| `document` | link to Document |  |  |

### BankAccount

Table `people_bankaccount`, address `/api/r/bank-accounts/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `bank_name` | char (120) | yes |  |
| `account_holder` | char (150) | yes |  |
| `account_number` | encrypted text | yes |  |
| `ifsc` | char (11) | yes |  |
| `effective_from` | date | yes |  |
| `verified` | boolean |  |  |
| `document` | link to Document |  |  |

### Nominee

Table `people_nominee`, address `/api/r/nominees/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `scheme` | char (20) | yes | One of: pf, gratuity, insurance |
| `name` | char (120) | yes |  |
| `relation` | char (40) | yes |  |
| `birth_date` | date |  |  |
| `share_percent` | decimal (5,2) |  |  |

### EmployeeDocument

Table `people_employeedocument`, address `/api/r/employee-documents/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `type` | link to DocumentType | yes |  |
| `number_last4` | char (4) |  |  |
| `file` | link to Document |  |  |
| `issued_on` | date |  |  |
| `expires_on` | date |  |  |
| `status` | char (20) |  | One of: submitted, verified, rejected |
| `remarks` | char (250) |  |  |

### CorrectionRequest

Table `people_correctionrequest`, address `/api/r/corrections/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `field` | char (40) | yes | One of: first_name, last_name, birth_date, gender, marital_status, blood_group, phone, personal_email, current_address, permanent_address |
| `old_value` | text |  |  |
| `new_value` | text | yes |  |
| `reason` | text |  |  |
| `document` | link to Document |  |  |

### Movement

Table `people_movement`, address `/api/r/movements/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `kind` | char (30) | yes | One of: transfer, department_change, designation_change, promotion, demotion, deputation, manager_change, employment_conversion, salary_revision |
| `effective_from` | date | yes |  |
| `effective_to` | date |  | For a deputation: when the person returns. |
| `new_company` | link to Company |  |  |
| `new_site` | link to Site |  |  |
| `new_department` | link to Department |  |  |
| `new_designation` | link to Designation |  |  |
| `new_grade` | link to Grade |  |  |
| `new_category` | link to EmployeeCategory |  |  |
| `new_manager` | link to Employee |  |  |
| `new_cost_centre` | link to CostCentre |  |  |
| `new_pay_cycle` | link to PayCycle |  |  |
| `new_ctc` | decimal (14,2) |  | New yearly cost to company, if pay changes. |
| `previous_values` | json |  |  |
| `reason` | text |  |  |
| `document` | link to Document |  |  |
| `applied` | boolean |  |  |

### ProbationReview

Table `people_probationreview`, address `/api/r/probation-reviews/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `due` | date | yes |  |
| `performance` | positivesmallinteger |  | 1 to 5 |
| `conduct` | positivesmallinteger |  | 1 to 5 |
| `attendance_rating` | positivesmallinteger |  | 1 to 5 |
| `feedback` | text |  |  |
| `decision` | char (20) |  | One of: confirm, extend, end_employment |
| `extend_to` | date |  |  |
| `previous_end` | date |  |  |

### Contract

Table `people_contract`, address `/api/r/contracts/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `kind` | char (20) | yes | One of: employment, fixed_term, apprenticeship, service, nda |
| `number` | char (40) |  |  |
| `start` | date | yes |  |
| `end` | date |  |  |
| `terms` | text |  |  |
| `template` | link to LetterTemplate |  |  |
| `signed_document` | link to Document |  |  |
| `renewal_of` | link to Contract |  |  |
| `trade` | char (100) |  | Apprenticeship trade. |
| `registration_number` | char (60) |  | Apprenticeship portal registration. |
| `completed_on` | date |  |  |

### Asset

Table `people_asset`, address `/api/r/assets/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `tag` | char (40) | yes |  |
| `name` | char (120) | yes |  |
| `kind` | char (20) | yes | One of: laptop, mobile, sim, id_card, ppe, uniform, tool, vehicle, other |
| `serial` | char (80) |  |  |
| `value` | decimal (14,2) |  |  |
| `company` | link to Company |  |  |
| `site` | link to Site |  |  |
| `status` | char (20) |  | One of: available, allocated, lost, retired |

### AssetAllocation

Table `people_assetallocation`, address `/api/r/asset-allocations/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `asset` | link to Asset | yes |  |
| `issued_on` | date |  |  |
| `acknowledged_at` | datetime |  |  |
| `returned_on` | date |  |  |
| `condition` | char (20) |  | One of: good, damaged, lost |
| `recovery_amount` | decimal (14,2) |  | Agreed and lawful recovery for loss or damage. |
| `replacement_due` | date |  | A reminder is sent before this date. |
| `remarks` | char (250) |  |  |

## Talent

```mermaid
erDiagram
  Company ||--o{ Requisition : company
  Site ||--o{ Requisition : site
  Department ||--o{ Requisition : department
  Designation ||--o{ Requisition : designation
  Employee |o--o{ Requisition : replaces
  Employee |o--o{ Requisition : requested_by
  Designation |o--o{ JobDescription : designation
  Requisition |o--o{ Job : requisition
  JobDescription |o--o{ Job : description
  Company ||--o{ Job : company
  Site ||--o{ Job : site
  Department ||--o{ Job : department
  Exam |o--o{ Job : exam
  User |o--o{ Job : recruiter
  Document |o--o{ Candidate : resume
  Agency |o--o{ Candidate : agency
  Employee |o--o{ Candidate : referred_by
  Employee |o--o{ Candidate : employee
  Job ||--o{ Application : job
  Candidate ||--o{ Application : candidate
  Application ||--o{ StageChange : application
  User |o--o{ StageChange : by
  Application ||--o| Screening : application
  Application ||--o{ Interview : application
  Interview ||--o{ Scorecard : interview
  Employee ||--o{ Scorecard : interviewer
  Application ||--o{ CandidateAssessment : application
  Job ||--o{ RecruitmentCost : job
  Agency |o--o{ RecruitmentCost : agency
  Application ||--o{ Offer : application
  Offer |o--o{ Offer : revises
  Designation ||--o{ Offer : designation
  Grade |o--o{ Offer : grade
  EmployeeCategory ||--o{ Offer : category
  Employee |o--o{ Offer : manager
  SalaryStructure ||--o{ Offer : structure
  Letter |o--o{ Offer : letter
  Application ||--o{ Verification : application
  Document |o--o{ Verification : document
  Candidate ||--o{ CandidateDocument : candidate
  DocumentType ||--o{ CandidateDocument : type
  Document ||--o{ CandidateDocument : file
  Designation |o--o{ Exam : designation
  User |o--o{ Exam : approved_by
  Exam ||--o{ ExamQuestion : exam
  Application ||--o{ ExamSitting : application
  Exam ||--o{ ExamSitting : exam
  Candidate ||--o{ ApplicationBlock : candidate
  Application |o--o{ ApplicationBlock : application
  User |o--o{ ApplicationBlock : lifted_by
```

### Requisition

Table `talent_requisition`, address `/api/r/requisitions/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `title` | char (150) | yes |  |
| `company` | link to Company | yes |  |
| `site` | link to Site | yes |  |
| `department` | link to Department | yes |  |
| `designation` | link to Designation | yes |  |
| `openings` | positiveinteger |  |  |
| `reason` | char (20) |  | One of: new_position, replacement, additional |
| `replaces` | link to Employee |  |  |
| `needed_by` | date |  |  |
| `budget_ctc` | decimal (14,2) |  | Yearly cost to company for each opening. |
| `justification` | text |  |  |
| `requested_by` | link to Employee |  |  |
| `approved_on` | date |  |  |

### JobDescription

Table `talent_jobdescription`, address `/api/r/job-descriptions/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | char (150) | yes |  |
| `designation` | link to Designation |  |  |
| `summary` | text | yes |  |
| `responsibilities` | text |  |  |
| `requirements` | text |  |  |
| `skills` | json |  |  |
| `min_experience` | decimal (4,1) |  |  |

### Job

Table `talent_job`, address `/api/r/jobs/`. A posting. It comes from an approved requisition.

| Field | Type | Required | Notes |
|---|---|---|---|
| `requisition` | link to Requisition |  |  |
| `description` | link to JobDescription |  |  |
| `title` | char (150) | yes |  |
| `slug` | slug (180) | yes |  |
| `company` | link to Company | yes |  |
| `site` | link to Site | yes |  |
| `department` | link to Department | yes |  |
| `openings` | positiveinteger |  |  |
| `employment_type` | char (20) |  | One of: FULL_TIME, PART_TIME, CONTRACTOR, TEMPORARY, INTERN |
| `body` | text | yes | Shown to candidates. |
| `skills` | json |  |  |
| `min_experience` | decimal (4,1) |  |  |
| `salary_min` | decimal (14,2) |  |  |
| `salary_max` | decimal (14,2) |  |  |
| `show_salary` | boolean |  |  |
| `internal` | boolean |  | Show on the internal job board. |
| `external` | boolean |  | Show on the careers site and feeds. |
| `needs_projects` | boolean |  | For software and design jobs. Without a working project link the project score is 0. |
| `criteria` | json |  |  |
| `process` | char (20) |  | One of: four_rounds, no_exam |
| `exam` | link to Exam |  | Leave empty to use the approved exam of the same designation. |
| `status` | char (20) |  | One of: draft, open, on_hold, filled, closed |
| `posted_on` | date |  |  |
| `closes_on` | date |  |  |
| `recruiter` | link to User |  |  |
| `promotion_criteria` | text |  | Who may apply from inside the company. |

### Agency

Table `talent_agency`, address `/api/r/agencies/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (150) | yes |  |
| `contact` | char (120) |  |  |
| `email` | char (254) |  |  |
| `phone` | char (20) |  |  |
| `fee_percent` | decimal (5,2) |  |  |
| `agreement_end` | date |  |  |
| `active` | boolean |  |  |

### Candidate

Table `talent_candidate`, address `/api/r/candidates/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (150) | yes |  |
| `email` | char (254) | yes |  |
| `phone` | char (20) |  |  |
| `location` | char (120) |  |  |
| `experience_years` | decimal (4,1) |  |  |
| `current_employer` | char (150) |  |  |
| `current_ctc` | decimal (14,2) |  |  |
| `expected_ctc` | decimal (14,2) |  |  |
| `notice_days` | positiveinteger |  |  |
| `skills` | json |  |  |
| `qualifications` | text |  |  |
| `resume` | link to Document |  |  |
| `resume_text` | text |  |  |
| `resume_links` | json |  |  |
| `source` | char (20) |  | One of: careers_site, referral, agency, job_portal, direct, internal, import |
| `agency` | link to Agency |  |  |
| `referred_by` | link to Employee |  |  |
| `employee` | link to Employee |  |  |
| `consent_at` | datetime |  |  |
| `joining` | encrypted text |  | What the candidate gave for joining, as JSON. |
| `talent_pool` | boolean |  |  |
| `pool_note` | char (250) |  |  |

### Application

Table `talent_application`, address `/api/r/applications/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `job` | link to Job | yes |  |
| `candidate` | link to Candidate | yes |  |
| `reference` | char (20) | yes |  |
| `stage` | char (20) |  | One of: applied, screening, shortlisted, assessment, interview, onsite, hr_interview, selected, offered, hired, rejected, withdrawn |
| `stage_since` | datetime |  |  |
| `applied_on` | date |  |  |
| `cover_note` | text |  |  |
| `channel` | char (60) |  | The site this application came through. |
| `answers` | json |  |  |
| `screening_note` | text |  |  |
| `eligible` | boolean |  |  |
| `rejection_reason` | char (30) |  | One of: not_eligible, skills, experience, salary, position_filled, failed_assessment, failed_interview, failed_verification, candidate_declined, other |
| `rejection_note` | text |  |  |
| `shortlisted_on` | date |  |  |
| `selected_on` | date |  |  |

### StageChange

Table `talent_stagechange`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `application` | link to Application | yes |  |
| `at` | datetime |  |  |
| `by` | link to User |  |  |
| `old` | char (20) | yes |  |
| `new` | char (20) | yes |  |
| `note` | text |  |  |

### Screening

Table `talent_screening`. What the software found about one application. It advises. Only a person moves or rejects anybody.

| Field | Type | Required | Notes |
|---|---|---|---|
| `application` | link to Application | yes |  |
| `status` | char (20) |  | One of: checking, done |
| `score` | positivesmallinteger |  |  |
| `match` | positivesmallinteger |  |  |
| `proof` | positivesmallinteger |  |  |
| `advice` | char (20) |  | One of: strong, possible, weak, look, turn_down |
| `reasons` | json |  |  |
| `requirements` | json |  |  |
| `differences` | json |  |  |
| `links` | json |  |  |
| `by` | char (10) |  |  |
| `note` | char (300) |  |  |
| `checked_at` | datetime |  |  |
| `next_check` | datetime |  |  |

### Interview

Table `talent_interview`, address `/api/r/interviews/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `application` | link to Application | yes |  |
| `round` | char (20) |  | One of: technical, onsite, hr, manager, panel, final |
| `starts_at` | datetime | yes |  |
| `minutes` | positiveinteger |  |  |
| `mode` | char (20) |  | One of: in_person, video, phone |
| `place` | char (250) |  | Room or meeting link. |
| `status` | char (20) |  | One of: scheduled, completed, cancelled, no_show |
| `result` | char (10) |  | One of: passed, failed |
| `result_note` | text |  |  |
| `reply` | char (20) |  | One of: waiting, accepted, declined, other_time |
| `reply_note` | char (300) |  |  |
| `replied_at` | datetime |  |  |
| `panel` | list of Employee | yes |  |

### Scorecard

Table `talent_scorecard`, address `/api/r/scorecards/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `interview` | link to Interview | yes |  |
| `interviewer` | link to Employee | yes |  |
| `scores` | json |  | Criterion and score from 1 to 5. |
| `strengths` | text |  |  |
| `concerns` | text |  |  |
| `salary_discussion` | text |  |  |
| `recommendation` | char (20) | yes | One of: strong_yes, yes, no, strong_no |

### CandidateAssessment

Table `talent_candidateassessment`, address `/api/r/candidate-assessments/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `application` | link to Application | yes |  |
| `name` | char (150) | yes |  |
| `taken_on` | date | yes |  |
| `score` | decimal (6,2) | yes |  |
| `max_score` | decimal (6,2) |  |  |
| `pass_score` | decimal (6,2) |  |  |
| `remarks` | text |  |  |

### RecruitmentCost

Table `talent_recruitmentcost`, address `/api/r/recruitment-costs/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `job` | link to Job | yes |  |
| `agency` | link to Agency |  |  |
| `kind` | char (20) | yes | One of: agency_fee, advertising, travel, assessment, other |
| `amount` | decimal (14,2) |  |  |
| `date` | date |  |  |
| `invoice_number` | char (60) |  |  |
| `paid_on` | date |  |  |

### Offer

Table `talent_offer`, address `/api/r/offers/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `application` | link to Application | yes |  |
| `version` | positiveinteger |  |  |
| `revises` | link to Offer |  |  |
| `designation` | link to Designation | yes |  |
| `grade` | link to Grade |  |  |
| `category` | link to EmployeeCategory | yes |  |
| `manager` | link to Employee |  |  |
| `structure` | link to SalaryStructure |  | Empty: the default of the company, so only the CTC is needed. |
| `annual_ctc` | decimal (14,2) |  |  |
| `breakup` | json |  |  |
| `over_budget` | decimal (14,2) |  | Yearly amount above the budget of the requisition. |
| `joining_on` | date | yes |  |
| `expires_on` | date | yes |  |
| `response` | char (20) |  | One of: not_sent, sent, accepted, declined, withdrawn, expired, superseded |
| `sent_at` | datetime |  |  |
| `responded_at` | datetime |  |  |
| `accepted_name` | char (150) |  |  |
| `response_note` | text |  |  |
| `letter` | link to Letter |  |  |

### Verification

Table `talent_verification`, address `/api/r/verifications/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `application` | link to Application | yes |  |
| `kind` | char (20) | yes | One of: employment, education, identity, reference, medical, police |
| `contact` | char (200) |  | Referee, former employer or clinic. |
| `status` | char (20) |  | One of: pending, clear, discrepancy, not_applicable |
| `findings` | text |  |  |
| `completed_on` | date |  |  |
| `document` | link to Document |  |  |

### CandidateDocument

Table `talent_candidatedocument`, address `/api/r/candidate-documents/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `candidate` | link to Candidate | yes |  |
| `type` | link to DocumentType | yes |  |
| `file` | link to Document | yes |  |
| `status` | char (20) |  | One of: submitted, verified, rejected |
| `remarks` | char (250) |  |  |

### Exam

Table `talent_exam`, address `/api/r/exams/`. Multiple-choice questions on what a role must know. The marking compares answers with a key that a person approved.

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | char (150) | yes |  |
| `designation` | link to Designation |  |  |
| `minutes` | positivesmallinteger |  |  |
| `asked` | positivesmallinteger |  | Drawn by chance for each candidate from all questions of the exam. |
| `pass_percent` | positivesmallinteger |  |  |
| `days_open` | positivesmallinteger |  | Days the candidate has to take it. |
| `status` | char (20) |  | One of: draft, approved, retired |
| `approved_by` | link to User |  |  |

### ExamQuestion

Table `talent_examquestion`, address `/api/r/exam-questions/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `exam` | link to Exam | yes |  |
| `topic` | char (80) |  |  |
| `text` | text | yes |  |
| `options` | json |  | Two to six answers. |
| `answer` | positivesmallinteger | yes | Number of the right answer, counted from 1. |
| `by_ai` | boolean |  |  |

### ExamSitting

Table `talent_examsitting`, address `/api/r/exam-sittings/`. One attempt. The questions are frozen when it starts, so a later change of the exam does not touch it.

| Field | Type | Required | Notes |
|---|---|---|---|
| `application` | link to Application | yes |  |
| `exam` | link to Exam | yes |  |
| `status` | char (20) |  | One of: invited, started, finished, expired, cancelled |
| `open_until` | datetime | yes |  |
| `camera` | boolean |  | Switch off for somebody who cannot use a camera. |
| `extra_minutes` | positivesmallinteger |  | More time, for example because of a disability. |
| `started_at` | datetime |  |  |
| `ends_at` | datetime |  |  |
| `finished_at` | datetime |  |  |
| `questions` | json |  |  |
| `answers` | json |  |  |
| `score` | positivesmallinteger |  | Percent |
| `passed` | boolean |  |  |
| `face` | encrypted text |  |  |
| `last_picture` | datetime |  |  |
| `flags` | json |  |  |
| `review` | char (20) |  | One of: none, to_review, accepted, not_accepted |
| `review_note` | text |  |  |

### ApplicationBlock

Table `talent_applicationblock`, address `/api/r/paused-candidates/`. Somebody who failed a round or turned an offer down cannot apply again for a while, for any job in the group.

| Field | Type | Required | Notes |
|---|---|---|---|
| `candidate` | link to Candidate | yes |  |
| `application` | link to Application |  |  |
| `reason` | char (20) | yes | One of: declined_offer, failed_round |
| `detail` | char (250) |  |  |
| `start` | date |  |  |
| `until` | date | yes |  |
| `lifted_at` | datetime |  |  |
| `lifted_by` | link to User |  |  |
| `lifted_note` | char (250) |  |  |
| `refused` | positiveinteger |  | Applications refused because of this. |

## Workforce

```mermaid
erDiagram
  Company |o--o{ AttendancePolicy : company
  Site |o--o{ AttendancePolicy : site
  EmployeeCategory |o--o{ AttendancePolicy : category
  Company |o--o{ Shift : company
  Employee |o--o{ ShiftAssignment : employee
  Department |o--o{ ShiftAssignment : department
  Site |o--o{ ShiftAssignment : site
  Shift ||--o{ ShiftAssignment : shift
  Site ||--o{ RotationPlan : site
  Employee ||--o{ RosterEntry : employee
  Shift |o--o{ RosterEntry : shift
  Employee ||--o{ ShiftRequest : employee
  Shift |o--o{ ShiftRequest : shift
  Employee |o--o{ ShiftRequest : swap_with
  Employee ||--o{ Punch : employee
  Site |o--o{ Punch : site
  Document |o--o{ Punch : photo
  User |o--o{ Punch : verified_by
  Employee ||--o{ AttendanceDay : employee
  Shift |o--o{ AttendanceDay : shift
  Employee ||--o{ Regularisation : employee
  Employee ||--o{ OutdoorRequest : employee
  Employee ||--o{ OvertimeRequest : employee
  PayrollRun |o--o{ OvertimeRequest : paid_in
  PayCycle ||--o{ AttendancePeriod : pay_cycle
  Company ||--o{ AttendancePeriod : company
  LeaveType ||--o{ LeavePolicy : leave_type
  Company |o--o{ LeavePolicy : company
  State |o--o{ LeavePolicy : state
  Site |o--o{ LeavePolicy : site
  EmployeeCategory |o--o{ LeavePolicy : category
  Employee ||--o{ LeaveLedger : employee
  LeaveType ||--o{ LeaveLedger : leave_type
  LeaveRequest |o--o{ LeaveLedger : request
  Employee ||--o{ LeaveRequest : employee
  LeaveType ||--o{ LeaveRequest : leave_type
  Document |o--o{ LeaveRequest : document
  Employee ||--o{ LeaveEncashment : employee
  LeaveType ||--o{ LeaveEncashment : leave_type
  PayrollRun |o--o{ LeaveEncashment : paid_in
  Site ||--o{ KioskDevice : site
  User |o--o{ KioskDevice : activated_by
  Site ||--o{ Camera : site
  Employee ||--o| FaceTemplate : employee
  User |o--o{ FaceTemplate : consent_witness
  KioskDevice |o--o{ KioskReview : device
  Camera |o--o{ KioskReview : camera
  Site ||--o{ KioskReview : site
  Document |o--o{ KioskReview : photo
  Employee |o--o{ KioskReview : suggestion
  Employee |o--o{ KioskReview : employee
  User |o--o{ KioskReview : decided_by
```

### AttendancePolicy

Table `workforce_attendancepolicy`, address `/api/r/attendance-policies/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (100) | yes |  |
| `company` | link to Company |  |  |
| `site` | link to Site |  |  |
| `category` | link to EmployeeCategory |  |  |
| `late_grace_minutes` | positiveinteger |  |  |
| `early_grace_minutes` | positiveinteger |  |  |
| `half_day_minutes` | positiveinteger |  | Work at least this long for half a day. |
| `full_day_minutes` | positiveinteger |  | Work at least this long for a full day. |
| `late_count_half_day` | positiveinteger |  | Every so many late arrivals in a period cost half a day. 0 turns this off. |
| `duplicate_window_minutes` | positiveinteger |  |  |
| `overtime_after_minutes` | positiveinteger |  | Overtime counts only past this many extra minutes. |
| `overtime_rate` | decimal (8,2) |  |  |
| `holiday_overtime_rate` | decimal (8,2) |  |  |
| `overtime_needs_approval` | boolean |  |  |
| `max_week_hours` | decimal (8,2) |  |  |
| `max_quarter_overtime` | decimal (8,2) |  |  |
| `min_rest_hours` | decimal (8,2) |  |  |
| `web_punch` | boolean |  |  |
| `require_location` | boolean |  |  |
| `unpaid_break` | boolean |  | Take the shift's break off working time when no break was punched. |

### Shift

Table `workforce_shift`, address `/api/r/shifts/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (20) | yes |  |
| `name` | char (80) | yes |  |
| `start` | time | yes |  |
| `end` | time | yes | Earlier than the start means it ends the next day. |
| `break_minutes` | positiveinteger |  |  |
| `allowance` | decimal (8,2) |  | Paid for each day worked on this shift. |
| `company` | link to Company |  |  |
| `active` | boolean |  |  |

### ShiftAssignment

Table `workforce_shiftassignment`, address `/api/r/shift-assignments/`. A default shift and week-off from a date. Roster entries override it day by day.

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee |  |  |
| `department` | link to Department |  |  |
| `site` | link to Site |  |  |
| `shift` | link to Shift | yes |  |
| `start` | date | yes |  |
| `end` | date |  |  |
| `week_offs` | json |  | 0 is Monday and 6 is Sunday. |

### RotationPlan

Table `workforce_rotationplan`, address `/api/r/rotation-plans/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (100) | yes |  |
| `site` | link to Site | yes |  |
| `pattern` | json |  | Shift codes in order, one per block. OFF is a week-off. |
| `block_days` | positiveinteger |  |  |
| `start` | date | yes |  |
| `active` | boolean |  |  |
| `employees` | list of Employee |  |  |

### RosterEntry

Table `workforce_rosterentry`, address `/api/r/roster/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `date` | date | yes |  |
| `shift` | link to Shift |  |  |
| `week_off` | boolean |  |  |
| `published` | boolean |  |  |

### ShiftRequest

Table `workforce_shiftrequest`, address `/api/r/shift-requests/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `kind` | char (10) |  | One of: change, swap |
| `date` | date | yes |  |
| `shift` | link to Shift |  | The shift you want. |
| `swap_with` | link to Employee |  |  |
| `reason` | text |  |  |

### Punch

Table `workforce_punch`, address `/api/r/punches/`. Raw punches are never edited. Corrections add new punches or mark one as ignored.

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `at` | datetime | yes |  |
| `direction` | char (10) |  | One of: in, out, break_out, break_in, auto, seen |
| `source` | char (20) | yes | One of: web, mobile, kiosk, camera, biometric, import, regularisation |
| `site` | link to Site |  |  |
| `client_id` | char (80) |  | Set by the device, so a repeated sync is ignored. |
| `latitude` | decimal (9,6) |  |  |
| `longitude` | decimal (9,6) |  |  |
| `distance_m` | positiveinteger |  |  |
| `outside_fence` | boolean |  |  |
| `photo` | link to Document |  |  |
| `match_score` | decimal (5,4) |  |  |
| `verified_by` | link to User |  |  |
| `ignored` | boolean |  |  |
| `received_at` | datetime |  |  |

### AttendanceDay

Table `workforce_attendanceday`, address `/api/r/attendance-days/`. The calculated result for one person on one day. Recalculated until the period is frozen.

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `date` | date | yes |  |
| `shift` | link to Shift |  |  |
| `status` | char (15) | yes | One of: present, half_day, absent, leave, half_leave, holiday, week_off, on_duty, wfh, not_employed |
| `first_in` | datetime |  |  |
| `last_out` | datetime |  |  |
| `worked_minutes` | positiveinteger |  |  |
| `break_minutes` | positiveinteger |  |  |
| `late_minutes` | positiveinteger |  |  |
| `early_minutes` | positiveinteger |  |  |
| `overtime_minutes` | positiveinteger |  |  |
| `payable` | decimal (3,2) |  |  |
| `lop` | decimal (3,2) |  |  |
| `exception` | char (30) |  | One of: missing_in, missing_out, outside_fence, short_rest, no_shift |
| `note` | char (200) |  |  |
| `frozen` | boolean |  |  |
| `calculated_at` | datetime |  |  |

### Regularisation

Table `workforce_regularisation`, address `/api/r/regularisations/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `date` | date | yes |  |
| `in_at` | datetime |  |  |
| `out_at` | datetime |  |  |
| `reason` | text | yes |  |
| `original` | json |  |  |
| `late` | boolean |  | Raised after the period was locked, so it is paid as an arrear. |

### OutdoorRequest

Table `workforce_outdoorrequest`, address `/api/r/outdoor-requests/`. On duty, work from home and gate pass.

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `kind` | char (20) | yes | One of: on_duty, wfh, gate_pass |
| `start` | date | yes |  |
| `end` | date | yes |  |
| `from_time` | time |  |  |
| `to_time` | time |  |  |
| `place` | char (200) |  |  |
| `purpose` | text | yes |  |

### OvertimeRequest

Table `workforce_overtimerequest`, address `/api/r/overtime-requests/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `date` | date | yes |  |
| `hours` | decimal (8,2) |  | Hours asked for. |
| `approved_hours` | decimal (8,2) |  |  |
| `worked_hours` | decimal (8,2) |  |  |
| `treat_as` | char (10) |  | One of: pay, comp_off |
| `reason` | text | yes |  |
| `paid_in` | link to PayrollRun |  |  |

### AttendancePeriod

Table `workforce_attendanceperiod`, address `/api/r/attendance-periods/`. Freezing a period stops attendance from changing after payroll has used it.

| Field | Type | Required | Notes |
|---|---|---|---|
| `pay_cycle` | link to PayCycle | yes |  |
| `company` | link to Company | yes |  |
| `start` | date | yes |  |
| `end` | date | yes |  |
| `frozen` | boolean |  |  |
| `frozen_at` | datetime |  |  |

### LeaveType

Table `workforce_leavetype`, address `/api/r/leave-types/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (10) | yes |  |
| `name` | char (80) | yes |  |
| `paid` | boolean |  |  |
| `kind` | char (20) |  | One of: regular, comp_off, maternity, paternity, unpaid |
| `colour` | char (9) |  |  |
| `active` | boolean |  |  |

### LeavePolicy

Table `workforce_leavepolicy`, address `/api/r/leave-policies/`. The most specific match wins: site, then state, company, category.

| Field | Type | Required | Notes |
|---|---|---|---|
| `leave_type` | link to LeaveType | yes |  |
| `company` | link to Company |  |  |
| `state` | link to State |  |  |
| `site` | link to Site |  |  |
| `category` | link to EmployeeCategory |  |  |
| `gender` | char (10) |  | One of: female, male |
| `days_per_year` | decimal (8,2) |  |  |
| `accrual` | char (10) |  | One of: yearly, monthly, none |
| `min_service_days` | positiveinteger |  |  |
| `max_balance` | decimal (8,2) |  |  |
| `allow_half_day` | boolean |  |  |
| `allow_negative` | decimal (8,2) |  | How far below zero the balance may go. |
| `sandwich` | boolean |  | Count holidays and week-offs that fall inside the leave. |
| `max_consecutive` | positiveinteger |  |  |
| `notice_days` | positiveinteger |  |  |
| `document_after_days` | positiveinteger |  |  |
| `carry_forward_max` | decimal (8,2) |  |  |
| `carry_forward_expiry_months` | positiveinteger |  | 0 means carried days do not expire. |
| `encash_max` | decimal (8,2) |  | Days that can be encashed at year end or exit. |
| `comp_off_expiry_days` | positiveinteger |  |  |

### LeaveLedger

Table `workforce_leaveledger`, address `/api/r/leave-ledger/`. Append-only. The balance is always the sum of these rows.

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `leave_type` | link to LeaveType | yes |  |
| `date` | date | yes |  |
| `kind` | char (20) | yes | One of: opening, accrual, taken, cancelled, adjustment, carry_forward, lapsed, encashed, comp_off, expired |
| `days` | decimal (8,2) |  |  |
| `expires_on` | date |  |  |
| `request` | link to LeaveRequest |  |  |
| `reference` | char (80) |  |  |
| `note` | char (250) |  |  |

### LeaveRequest

Table `workforce_leaverequest`, address `/api/r/leave-requests/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `leave_type` | link to LeaveType | yes |  |
| `start` | date | yes |  |
| `end` | date | yes |  |
| `half` | char (10) |  | One of: start, end |
| `days` | decimal (8,2) |  |  |
| `reason` | text |  |  |
| `document` | link to Document |  |  |
| `counted_dates` | json |  |  |
| `late` | boolean |  |  |

### LeaveEncashment

Table `workforce_leaveencashment`, address `/api/r/leave-encashments/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `leave_type` | link to LeaveType | yes |  |
| `days` | decimal (8,2) |  |  |
| `paid_in` | link to PayrollRun |  |  |

### KioskDevice

Table `workforce_kioskdevice`, address `/api/r/kiosk-devices/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (100) | yes |  |
| `site` | link to Site | yes |  |
| `token_hash` | char (64) | yes |  |
| `activated_by` | link to User |  |  |
| `last_seen` | datetime |  |  |
| `active` | boolean |  |  |

### Camera

Table `workforce_camera`, address `/api/r/cameras/`. A network camera at a gate. The program behind `manage.py watch_cameras` reads its RTSP stream.

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (100) | yes |  |
| `site` | link to Site | yes |  |
| `address` | char (300) | yes | For example rtsp://192.168.1.20:554/stream1. The camera's manual gives the last part. |
| `username` | char (100) |  |  |
| `password` | encrypted text |  |  |
| `direction` | char (10) |  | With one camera for both ways, the first time a person is seen counts as in and the last as out. One of: in, out, seen |
| `gap_minutes` | positivesmallinteger |  | The same person is recorded again only after this many minutes. |
| `active` | boolean |  |  |
| `status` | char (10) |  | One of: waiting, online, offline |
| `last_seen` | datetime |  |  |
| `last_error` | char (200) |  |  |
| `lost_at` | datetime |  |  |
| `told_at` | datetime |  |  |

### FaceTemplate

Table `workforce_facetemplate`, address `/api/r/face-templates/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `adapter` | char (30) | yes |  |
| `data` | encrypted text | yes |  |
| `consent_at` | datetime | yes |  |
| `consent_text` | text | yes |  |
| `cameras` | boolean |  | The worker also agreed to be recognised by the cameras at the gate. |
| `consent_witness` | link to User |  |  |

### KioskReview

Table `workforce_kioskreview`, address `/api/r/kiosk-reviews/`. An uncertain match, waiting for the supervisor to decide.

| Field | Type | Required | Notes |
|---|---|---|---|
| `device` | link to KioskDevice |  |  |
| `camera` | link to Camera |  |  |
| `site` | link to Site | yes |  |
| `at` | datetime | yes |  |
| `client_id` | char (80) | yes |  |
| `direction` | char (10) |  |  |
| `photo` | link to Document |  |  |
| `claimed_code` | char (30) |  |  |
| `suggestion` | link to Employee |  |  |
| `score` | decimal (5,4) |  |  |
| `reason` | char (120) | yes |  |
| `status` | char (10) |  | One of: open, accepted, rejected |
| `employee` | link to Employee |  |  |
| `decided_by` | link to User |  |  |

## Contractors

```mermaid
erDiagram
  Contractor ||--o{ WorkOrder : contractor
  Company ||--o{ WorkOrder : company
  Site ||--o{ WorkOrder : site
  Employee ||--o{ Deployment : worker
  WorkOrder ||--o{ Deployment : work_order
  Site ||--o{ Deployment : site
  Shift |o--o{ Deployment : shift
  Contractor ||--o{ ContractorDocument : contractor
  DocumentType ||--o{ ContractorDocument : type
  Document |o--o{ ContractorDocument : file
  WorkOrder ||--o{ WageStatement : work_order
  Document |o--o{ WageStatement : payment_evidence
```

### Contractor

Table `contractors_contractor`, address `/api/r/contractors/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `contact` | char (120) |  |  |
| `phone` | char (20) |  |  |
| `email` | char (254) |  |  |
| `licence_number` | char (60) |  |  |
| `licence_expiry` | date |  |  |
| `pf_code` | char (30) |  |  |
| `esi_code` | char (30) |  |  |
| `active` | boolean |  |  |

### WorkOrder

Table `contractors_workorder`, address `/api/r/work-orders/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `number` | char (60) | yes |  |
| `contractor` | link to Contractor | yes |  |
| `company` | link to Company | yes |  |
| `site` | link to Site | yes |  |
| `start` | date | yes |  |
| `end` | date | yes |  |
| `approved_manpower` | positiveinteger |  |  |
| `daily_rate` | decimal (14,2) |  | Billing rate for one worker-day. |
| `service_charge_percent` | decimal (5,2) |  |  |
| `scope` | text |  |  |
| `status` | char (20) |  | One of: active, completed, terminated |

### Deployment

Table `contractors_deployment`, address `/api/r/deployments/`. A worker placed at a site under a work order.

| Field | Type | Required | Notes |
|---|---|---|---|
| `worker` | link to Employee | yes |  |
| `work_order` | link to WorkOrder | yes |  |
| `site` | link to Site | yes |  |
| `shift` | link to Shift |  |  |
| `start` | date | yes |  |
| `end` | date |  |  |
| `daily_wage` | decimal (14,2) |  |  |
| `safety_inducted_on` | date |  |  |
| `ppe_issued` | json |  |  |
| `demobilised_on` | date |  |  |
| `clearance` | text |  | Demobilisation: items returned, dues settled, pass surrendered. |

### ContractorDocument

Table `contractors_contractordocument`, address `/api/r/contractor-documents/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `contractor` | link to Contractor | yes |  |
| `type` | link to DocumentType | yes |  |
| `period` | char (20) |  |  |
| `file` | link to Document |  |  |
| `expires_on` | date |  |  |
| `status` | char (20) |  | One of: pending, submitted, verified, rejected |

### WageStatement

Table `contractors_wagestatement`, address `/api/r/wage-statements/`. Days and wages of one contractor for one month, built from attendance.

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `work_order` | link to WorkOrder | yes |  |
| `start` | date | yes |  |
| `end` | date | yes |  |
| `lines` | json |  |  |
| `worker_days` | decimal (12,2) |  |  |
| `overtime_hours` | decimal (12,2) |  |  |
| `wages` | decimal (14,2) |  |  |
| `billed_amount` | decimal (14,2) |  | Amount on the contractor's invoice. |
| `invoice_number` | char (60) |  |  |
| `verified_amount` | decimal (14,2) |  |  |
| `payment_evidence` | link to Document |  |  |
| `wages_paid_on` | date |  |  |

## Payroll

```mermaid
erDiagram
  Company |o--o{ PayCycle : company
  Company |o--o{ SalaryStructure : company
  Grade |o--o{ SalaryStructure : grade
  EmployeeCategory |o--o{ SalaryStructure : category
  SalaryStructure ||--o{ StructureLine : structure
  SalaryComponent ||--o{ StructureLine : component
  SalaryComponent |o--o{ StructureLine : of_component
  Employee ||--o{ EmployeeSalary : employee
  SalaryStructure ||--o{ EmployeeSalary : structure
  Movement |o--o{ EmployeeSalary : movement
  Company |o--o{ StatutoryRule : company
  PayCycle ||--o{ PayrollRun : pay_cycle
  Company ||--o{ PayrollRun : company
  User |o--o{ PayrollRun : prepared_by
  User |o--o{ PayrollRun : verified_by
  User |o--o{ PayrollRun : approved_by
  PayrollRun ||--o{ Payslip : run
  Employee ||--o{ Payslip : employee
  Company ||--o{ Payslip : company
  Site ||--o{ Payslip : site
  Department |o--o{ Payslip : department
  CostCentre |o--o{ Payslip : cost_centre
  Payslip ||--o{ PayslipLine : payslip
  PayrollRun ||--o{ PayrollException : run
  Employee |o--o{ PayrollException : employee
  User |o--o{ PayrollException : accepted_by
  Employee ||--o{ PayAdjustment : employee
  SalaryComponent ||--o{ PayAdjustment : component
  PayrollRun |o--o{ PayAdjustment : paid_in
  Payslip ||--o| SalaryPayment : payslip
  Employee ||--o{ SalaryPayment : employee
  PayrollRun ||--o{ Journal : run
  Company ||--o{ Journal : company
  Employee ||--o{ Loan : employee
  LoanType ||--o{ Loan : type
  Loan ||--o{ LoanEntry : loan
  PayrollRun |o--o{ LoanEntry : run
  ClaimType ||--o{ ClaimLimit : claim_type
  Grade |o--o{ ClaimLimit : grade
  EmployeeCategory |o--o{ ClaimLimit : category
  Designation |o--o{ ClaimLimit : designation
  Employee ||--o{ TravelRequest : employee
  Employee ||--o{ Claim : employee
  ClaimType ||--o{ Claim : type
  TravelRequest |o--o{ Claim : travel
  Document |o--o{ Claim : bill
  Claim |o--o{ Claim : duplicate_of
  PayrollRun |o--o{ Claim : paid_in
  Employee ||--o{ TaxDeclaration : employee
  TaxDeclaration ||--o{ TaxProof : declaration
  Document |o--o{ TaxProof : file
  Company ||--o{ ComplianceItem : company
  State |o--o{ ComplianceItem : state
  User |o--o{ ComplianceItem : owner
  Document |o--o{ ComplianceItem : evidence
  State ||--o{ MinimumWage : state
  EmployeeCategory |o--o{ MinimumWage : category
  Company |o--o{ BenefitScheme : company
  Employee ||--o{ BenefitEnrolment : employee
  BenefitScheme ||--o{ BenefitEnrolment : scheme
  Document |o--o{ BenefitEnrolment : card
  BenefitEnrolment ||--o{ MedicalClaim : enrolment
  Employee ||--o{ MedicalClaim : employee
  Document |o--o{ MedicalClaim : bill
  ExitCase ||--o| Settlement : exit
  Employee ||--o{ Settlement : employee
  User |o--o{ Settlement : prepared_by
  User |o--o{ Settlement : verified_by
  User |o--o{ Settlement : approved_by
```

### PayCycle

Table `payroll_paycycle`, address `/api/r/pay-cycles/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (20) | yes |  |
| `name` | char (80) | yes |  |
| `start_day` | positivesmallinteger |  | 1 for the first to the last day of the month; 26 for the 26th to the 25th. |
| `pay_day` | positivesmallinteger |  | Day of the following month on which salary is due. |
| `cutoff_days` | positivesmallinteger |  | Approvals must be finished this many days after the period ends. |
| `day_basis` | char (20) |  | One of: calendar, fixed_26, fixed_30 |
| `company` | link to Company |  |  |
| `active` | boolean |  |  |

### SalaryComponent

Table `payroll_salarycomponent`, address `/api/r/salary-components/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (20) | yes |  |
| `name` | char (80) | yes |  |
| `kind` | char (10) |  | One of: earning, deduction, employer |
| `prorate` | boolean |  | Reduce for unpaid days. The full amount is paid for full attendance. |
| `taxable` | boolean |  |  |
| `pf_wage` | boolean |  | Counts towards provident fund wages. |
| `esi_wage` | boolean |  | Counts towards ESI wages. |
| `gratuity_wage` | boolean |  |  |
| `bonus_wage` | boolean |  |  |
| `code_exclusion` | boolean |  | An exclusion under the labour codes, tested against the 50% limit. |
| `variable` | boolean |  | Entered each month instead of coming from the structure. |
| `in_ctc` | boolean |  | Switch off for pay that comes on top of the CTC. |
| `ledger_code` | char (30) |  |  |
| `order` | positiveinteger |  |  |
| `active` | boolean |  |  |

### SalaryStructure

Table `payroll_salarystructure`, address `/api/r/salary-structures/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (100) | yes |  |
| `company` | link to Company |  |  |
| `grade` | link to Grade |  |  |
| `category` | link to EmployeeCategory |  |  |
| `is_default` | boolean |  | One for each company, grade and category. The closest match is used. |
| `employer_in_ctc` | boolean |  | The balance component is lowered by the employer's share, so that everything together is the CTC. |
| `active` | boolean |  |  |

### StructureLine

Table `payroll_structureline`, address `/api/r/structure-lines/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `structure` | link to SalaryStructure | yes |  |
| `component` | link to SalaryComponent | yes |  |
| `calc` | char (15) |  | One of: fixed, percent_ctc, percent_of, formula, balance |
| `amount` | decimal (14,2) |  | Rupees, or a percentage. |
| `of_component` | link to SalaryComponent |  |  |
| `formula` | char (300) |  | For example: min(BASIC * 0.4, 20000) |
| `order` | positiveinteger |  |  |

### EmployeeSalary

Table `payroll_employeesalary`, address `/api/r/salaries/`. Effective-dated pay. A revision closes the old row and opens a new one.

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `structure` | link to SalaryStructure |  | Empty: the default of the company. |
| `start` | date | yes |  |
| `end` | date |  |  |
| `annual_ctc` | decimal (14,2) |  |  |
| `daily_rate` | decimal (14,2) |  | For daily-wage workers. |
| `amounts` | json |  | Monthly amount by component code, frozen when saved. |
| `reason` | char (30) |  | One of: joining, increment, promotion, correction, market, import |
| `movement` | link to Movement |  |  |

### StatutoryRule

Table `payroll_statutoryrule`, address `/api/r/statutory-rules/`. Every statutory number lives here, with its dates and its source. None is written into code.

| Field | Type | Required | Notes |
|---|---|---|---|
| `key` | char (40) | yes |  |
| `company` | link to Company |  | Empty for the rule of the law. A row for a company is used there instead. |
| `jurisdiction` | char (80) |  | Empty for all India; a state code; or STATE/Local body. |
| `start` | date | yes |  |
| `end` | date |  |  |
| `value` | json |  |  |
| `source` | char (300) | yes |  |
| `source_url` | char (400) |  |  |
| `verified_by` | char (120) |  | The payroll professional who checked this value. |
| `verified_on` | date |  |  |
| `note` | text |  |  |

### PayrollRun

Table `payroll_payrollrun`, address `/api/r/payroll-runs/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `pay_cycle` | link to PayCycle | yes |  |
| `company` | link to Company | yes |  |
| `start` | date | yes |  |
| `end` | date | yes |  |
| `pay_date` | date | yes |  |
| `kind` | char (12) |  | One of: regular, settlement |
| `status` | char (20) |  | One of: draft, simulated, verified, approved, locked, paid |
| `prepared_by` | link to User |  |  |
| `verified_by` | link to User |  |  |
| `approved_by` | link to User |  |  |
| `calculated_at` | datetime |  |  |
| `locked_at` | datetime |  |  |
| `published_at` | datetime |  |  |
| `totals` | json |  |  |
| `seconds` | decimal (8,2) |  |  |

### Payslip

Table `payroll_payslip`, address `/api/r/payslips/`. Rewritten on every recalculation, then unchangeable once the run is locked (a trigger enforces it).

| Field | Type | Required | Notes |
|---|---|---|---|
| `run` | link to PayrollRun | yes |  |
| `employee` | link to Employee | yes |  |
| `company` | link to Company | yes |  |
| `site` | link to Site | yes |  |
| `department` | link to Department |  |  |
| `cost_centre` | link to CostCentre |  |  |
| `start` | date | yes |  |
| `end` | date | yes |  |
| `period_days` | decimal (8,2) |  |  |
| `payable_days` | decimal (8,2) |  |  |
| `lop_days` | decimal (8,2) |  |  |
| `overtime_hours` | decimal (8,2) |  |  |
| `gross` | decimal (14,2) |  |  |
| `deductions` | decimal (14,2) |  |  |
| `net` | decimal (14,2) |  |  |
| `employer_cost` | decimal (14,2) |  |  |
| `pf_wage` | decimal (14,2) |  |  |
| `eps_wage` | decimal (14,2) |  |  |
| `esi_wage` | decimal (14,2) |  |  |
| `taxable` | decimal (14,2) |  |  |
| `tds` | decimal (14,2) |  |  |
| `held` | boolean |  |  |
| `data` | json |  |  |

### PayslipLine

Table `payroll_payslipline`, address `/api/r/payslip-lines/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `payslip` | link to Payslip | yes |  |
| `code` | char (20) | yes |  |
| `name` | char (80) | yes |  |
| `kind` | char (10) | yes |  |
| `full_amount` | decimal (14,2) |  |  |
| `amount` | decimal (14,2) |  |  |
| `explanation` | text |  |  |
| `order` | positiveinteger |  |  |

### PayrollException

Table `payroll_payrollexception`, address `/api/r/payroll-exceptions/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `run` | link to PayrollRun | yes |  |
| `employee` | link to Employee |  |  |
| `severity` | char (10) | yes | One of: blocker, warning, info |
| `code` | char (40) | yes |  |
| `message` | char (300) | yes |  |
| `accepted_by` | link to User |  |  |
| `accepted_note` | char (250) |  |  |

### PayAdjustment

Table `payroll_payadjustment`, address `/api/r/adjustments/`. One-off earnings, deductions and arrears that go into the next run.

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `component` | link to SalaryComponent | yes |  |
| `amount` | decimal (14,2) |  | Always positive. The component decides whether it adds or deducts. |
| `pay_on` | date | yes | Goes into the run whose period contains this date, or the next one. |
| `reason` | char (250) | yes |  |
| `source` | char (30) |  |  |
| `source_key` | char (100) |  |  |
| `paid_in` | link to PayrollRun |  |  |

### SalaryPayment

Table `payroll_salarypayment`, address `/api/r/payments/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `payslip` | link to Payslip | yes |  |
| `employee` | link to Employee | yes |  |
| `amount` | decimal (14,2) |  |  |
| `status` | char (20) |  | One of: pending, sent, paid, failed, held |
| `reference` | char (80) |  |  |
| `paid_on` | date |  |  |
| `failure` | char (250) |  |  |
| `hold_reason` | char (250) |  |  |

### Journal

Table `payroll_journal`, address `/api/r/journals/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `run` | link to PayrollRun | yes |  |
| `company` | link to Company | yes |  |
| `date` | date | yes |  |
| `lines` | json |  |  |
| `total` | decimal (14,2) |  |  |
| `posted_at` | datetime |  |  |
| `reference` | char (80) |  |  |

### LoanType

Table `payroll_loantype`, address `/api/r/loan-types/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (80) | yes |  |
| `kind` | char (10) |  | One of: loan, advance |
| `interest_percent` | decimal (5,2) |  |  |
| `max_months_pay` | decimal (8,2) |  | Limit, as a multiple of monthly gross. |
| `max_instalments` | positiveinteger |  |  |
| `min_service_months` | positiveinteger |  |  |
| `active` | boolean |  |  |

### Loan

Table `payroll_loan`, address `/api/r/loans/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `type` | link to LoanType | yes |  |
| `amount` | decimal (14,2) |  |  |
| `instalments` | positiveinteger |  |  |
| `emi` | decimal (14,2) |  |  |
| `start_recovery` | date | yes |  |
| `purpose` | text |  |  |
| `disbursed_on` | date |  |  |
| `disbursement_reference` | char (80) |  |  |
| `schedule` | json |  |  |
| `closed_on` | date |  |  |

### LoanEntry

Table `payroll_loanentry`, address `/api/r/loan-entries/`. The loan ledger. Outstanding is the sum of the amounts.

| Field | Type | Required | Notes |
|---|---|---|---|
| `loan` | link to Loan | yes |  |
| `date` | date | yes |  |
| `kind` | char (20) | yes | One of: disbursed, interest, recovery, adjustment, settlement, waiver |
| `amount` | decimal (14,2) |  | Positive adds to what is owed; negative reduces it. |
| `run` | link to PayrollRun |  |  |
| `note` | char (250) |  |  |

### ClaimType

Table `payroll_claimtype`, address `/api/r/claim-types/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (80) | yes |  |
| `needs_bill` | boolean |  |  |
| `taxable` | boolean |  |  |
| `active` | boolean |  |  |

### ClaimLimit

Table `payroll_claimlimit`, address `/api/r/claim-limits/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `claim_type` | link to ClaimType | yes |  |
| `grade` | link to Grade |  |  |
| `category` | link to EmployeeCategory |  |  |
| `designation` | link to Designation |  |  |
| `per_claim` | decimal (14,2) |  |  |
| `per_month` | decimal (14,2) |  |  |

### TravelRequest

Table `payroll_travelrequest`, address `/api/r/travel-requests/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `purpose` | char (250) | yes |  |
| `destination` | char (150) | yes |  |
| `start` | date | yes |  |
| `end` | date | yes |  |
| `estimated_cost` | decimal (14,2) |  |  |
| `advance_requested` | decimal (14,2) |  |  |
| `advance_paid` | decimal (14,2) |  |  |
| `advance_paid_on` | date |  |  |
| `settled` | boolean |  |  |

### Claim

Table `payroll_claim`, address `/api/r/claims/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `type` | link to ClaimType | yes |  |
| `travel` | link to TravelRequest |  |  |
| `expense_date` | date | yes |  |
| `amount` | decimal (14,2) |  |  |
| `approved_amount` | decimal (14,2) |  |  |
| `vendor` | char (150) |  |  |
| `invoice_number` | char (60) |  |  |
| `description` | text |  |  |
| `bill` | link to Document |  |  |
| `duplicate_of` | link to Claim |  |  |
| `over_limit` | boolean |  |  |
| `pay_with` | char (10) |  | One of: payroll, separate |
| `paid_on` | date |  |  |
| `paid_in` | link to PayrollRun |  |  |
| `payment_reference` | char (80) |  |  |

### TaxDeclaration

Table `payroll_taxdeclaration`, address `/api/r/tax-declarations/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `year` | char (7) | yes | Tax year, for example 2026-27. |
| `regime` | char (5) |  | One of: new, old |
| `rent_paid` | decimal (14,2) |  | Rent paid in the year. |
| `metro` | boolean |  |  |
| `section_80c` | decimal (14,2) |  |  |
| `section_80d` | decimal (14,2) |  |  |
| `home_loan_interest` | decimal (14,2) |  |  |
| `other_deductions` | decimal (14,2) |  |  |
| `other_income` | decimal (14,2) |  |  |
| `previous_income` | decimal (14,2) |  | Salary from an earlier employer this year. |
| `previous_tds` | decimal (14,2) |  |  |
| `previous_pf` | decimal (14,2) |  |  |

### TaxProof

Table `payroll_taxproof`, address `/api/r/tax-proofs/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `declaration` | link to TaxDeclaration | yes |  |
| `section` | char (30) | yes | One of: rent_paid, section_80c, section_80d, home_loan_interest, other_deductions |
| `amount` | decimal (14,2) |  |  |
| `accepted_amount` | decimal (14,2) |  |  |
| `file` | link to Document |  |  |
| `status` | char (20) |  | One of: submitted, accepted, rejected |
| `remarks` | char (250) |  |  |

### ComplianceItem

Table `payroll_complianceitem`, address `/api/r/compliance-items/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (150) | yes |  |
| `law` | char (30) | yes | One of: pf, esi, pt, lwf, tds, gratuity, bonus, labour, other |
| `company` | link to Company | yes |  |
| `state` | link to State |  |  |
| `period` | char (30) |  |  |
| `due` | date | yes |  |
| `owner` | link to User |  |  |
| `status` | char (20) |  | One of: pending, filed, not_applicable |
| `liability` | decimal (14,2) |  |  |
| `paid_amount` | decimal (14,2) |  |  |
| `challan_number` | char (80) |  |  |
| `paid_on` | date |  |  |
| `filed_on` | date |  |  |
| `evidence` | link to Document |  |  |
| `remarks` | text |  |  |

### MinimumWage

Table `payroll_minimumwage`, address `/api/r/minimum-wages/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `state` | link to State | yes |  |
| `skill` | char (20) | yes | One of: unskilled, semi_skilled, skilled, highly_skilled |
| `zone` | char (40) |  |  |
| `category` | link to EmployeeCategory |  |  |
| `daily_amount` | decimal (14,2) |  |  |
| `start` | date | yes |  |
| `end` | date |  |  |
| `source` | char (300) | yes |  |
| `verified_by` | char (120) |  |  |

### BenefitScheme

Table `payroll_benefitscheme`, address `/api/r/benefit-schemes/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (120) | yes |  |
| `kind` | char (20) | yes | One of: medical_insurance, accident_insurance, life_insurance, welfare, canteen, transport, accommodation, uniform_ppe, other |
| `company` | link to Company |  |  |
| `provider` | char (150) |  |  |
| `policy_number` | char (80) |  |  |
| `start` | date |  |  |
| `renews_on` | date |  |  |
| `cover_amount` | decimal (14,2) |  |  |
| `employer_cost` | decimal (14,2) |  | For one employee each month. |
| `employee_cost` | decimal (14,2) |  | Taken from salary each month. |
| `eligibility` | json |  | Conditions on the employee. |
| `covers_dependants` | boolean |  |  |
| `capacity` | positiveinteger |  | Seats or rooms. 0 means no limit. |
| `helpline` | char (60) |  | The number people call at the hospital. Shown on their first screen. |
| `claim_help` | text |  | One step on each line. Shown on the first screen of everybody who is covered. |
| `active` | boolean |  |  |

### BenefitEnrolment

Table `payroll_benefitenrolment`, address `/api/r/benefit-enrolments/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `scheme` | link to BenefitScheme | yes |  |
| `start` | date |  |  |
| `end` | date |  |  |
| `member_number` | char (60) |  |  |
| `detail` | char (200) |  | Route and stop, room number, or size issued. |
| `card` | link to Document |  | The person can open it from their first screen. |
| `dependants` | list of FamilyMember |  |  |

### MedicalClaim

Table `payroll_medicalclaim`, address `/api/r/medical-claims/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `enrolment` | link to BenefitEnrolment | yes |  |
| `employee` | link to Employee | yes |  |
| `patient` | char (120) | yes |  |
| `hospital` | char (200) |  |  |
| `treated_on` | date | yes |  |
| `amount` | decimal (14,2) |  |  |
| `settled_amount` | decimal (14,2) |  |  |
| `status` | char (20) |  | One of: submitted, with_insurer, settled, rejected |
| `bill` | link to Document |  |  |

### Settlement

Table `payroll_settlement`, address `/api/r/settlements/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `exit` | link to ExitCase | yes |  |
| `employee` | link to Employee | yes |  |
| `status` | char (20) |  | One of: draft, hr_verified, approved, paid |
| `due` | date |  |  |
| `lines` | json |  |  |
| `payable` | decimal (14,2) |  |  |
| `recoverable` | decimal (14,2) |  |  |
| `net` | decimal (14,2) |  | Negative means the employee owes the company. |
| `prepared_by` | link to User |  |  |
| `verified_by` | link to User |  |  |
| `approved_by` | link to User |  |  |
| `paid_on` | date |  |  |
| `reference` | char (80) |  |  |
| `runs` | list of PayrollRun |  |  |

## Performance

```mermaid
erDiagram
  Department |o--o{ Kra : department
  Kra ||--o{ Kpi : kra
  Designation |o--o{ Kpi : designation
  Company |o--o{ ReviewCycle : company
  Employee ||--o{ Goal : employee
  Goal |o--o{ Goal : parent
  ReviewCycle ||--o{ Goal : cycle
  Kpi |o--o{ Goal : kpi
  Employee ||--o{ Appraisal : employee
  ReviewCycle ||--o{ Appraisal : cycle
  Employee |o--o{ Appraisal : reviewer
  Appraisal ||--o{ Feedback : appraisal
  Employee ||--o{ Feedback : giver
  Employee ||--o{ ImprovementPlan : employee
  Employee |o--o{ Trainer : employee
  Skill |o--o{ Course : skill
  Course ||--o{ Lesson : course
  Document |o--o{ Lesson : file
  Course ||--o{ Question : course
  Course ||--o{ TrainingSession : course
  Company |o--o{ TrainingSession : company
  Site |o--o{ TrainingSession : site
  Trainer |o--o{ TrainingSession : trainer
  Employee ||--o{ Enrolment : employee
  Course ||--o{ Enrolment : course
  TrainingSession |o--o{ Enrolment : session
  Designation ||--o{ CompetencyRequirement : designation
  Skill ||--o{ CompetencyRequirement : skill
  Employee ||--o{ EmployeeSkill : employee
  Skill ||--o{ EmployeeSkill : skill
  Employee ||--o{ Certification : employee
  Document |o--o{ Certification : file
  Designation ||--o{ CareerPath : from_designation
  Designation ||--o{ CareerPath : to_designation
  Employee ||--o{ DevelopmentPlan : employee
  Skill |o--o{ DevelopmentPlan : skill
  Employee ||--o{ TalentReview : employee
  Position ||--o{ Successor : position
  Employee ||--o{ Successor : employee
  Department |o--o{ AwardCategory : department
  AwardCategory ||--o{ AwardNomination : category
  Employee ||--o{ AwardNomination : employee
  Employee |o--o{ AwardNomination : nominated_by
  Document |o--o{ AwardNomination : evidence
  AwardNomination ||--o{ AwardScore : nomination
  Employee ||--o{ AwardScore : judge
```

### Kra

Table `performance_kra`, address `/api/r/kras/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (150) | yes |  |
| `description` | text |  |  |
| `department` | link to Department |  |  |

### Kpi

Table `performance_kpi`, address `/api/r/kpis/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `kra` | link to Kra | yes |  |
| `name` | char (150) | yes |  |
| `unit` | char (30) |  |  |
| `higher_is_better` | boolean |  |  |
| `designation` | link to Designation |  |  |

### ReviewCycle

Table `performance_reviewcycle`, address `/api/r/review-cycles/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (120) | yes |  |
| `kind` | char (20) |  | One of: monthly, quarterly, half_yearly, annual |
| `company` | link to Company |  |  |
| `start` | date | yes |  |
| `end` | date | yes |  |
| `self_due` | date | yes |  |
| `manager_due` | date | yes |  |
| `status` | char (20) |  | One of: planned, active, calibration, closed |
| `increment_guide` | json |  | Suggested increment percent for each rating. |

### Goal

Table `performance_goal`, address `/api/r/goals/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `title` | char (200) | yes |  |
| `level` | char (15) |  | One of: organisation, department, individual |
| `parent` | link to Goal |  |  |
| `cycle` | link to ReviewCycle | yes |  |
| `kpi` | link to Kpi |  |  |
| `target` | decimal (14,2) |  |  |
| `achieved` | decimal (14,2) |  |  |
| `weight` | positiveinteger |  | Percent of the total score. |
| `due` | date |  |  |
| `status` | char (20) |  | One of: proposed, agreed, completed, dropped |
| `midyear_note` | text |  |  |

### Appraisal

Table `performance_appraisal`, address `/api/r/appraisals/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `cycle` | link to ReviewCycle | yes |  |
| `reviewer` | link to Employee |  |  |
| `stage` | char (20) |  | One of: self, manager, calibration, approval, completed |
| `self_comment` | text |  |  |
| `self_rating` | decimal (3,1) |  |  |
| `midyear_comment` | text |  |  |
| `manager_comment` | text |  |  |
| `manager_rating` | decimal (3,1) |  |  |
| `goal_score` | decimal (8,2) |  |  |
| `final_rating` | decimal (3,1) |  |  |
| `calibration_note` | text |  |  |
| `recommended_increment` | decimal (5,2) |  | Percent. A person must approve it. |
| `promotion_recommended` | boolean |  |  |
| `completed_at` | datetime |  |  |

### Feedback

Table `performance_feedback`, address `/api/r/feedback/`. Peer and 360-degree feedback. The person being reviewed sees the content without the name.

| Field | Type | Required | Notes |
|---|---|---|---|
| `appraisal` | link to Appraisal | yes |  |
| `giver` | link to Employee | yes |  |
| `relation` | char (20) |  | One of: peer, report, stakeholder, manager |
| `rating` | decimal (3,1) |  |  |
| `strengths` | text |  |  |
| `improvements` | text |  |  |
| `submitted_at` | datetime |  |  |

### ImprovementPlan

Table `performance_improvementplan`, address `/api/r/improvement-plans/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `start` | date | yes |  |
| `end` | date | yes |  |
| `goals` | text | yes |  |
| `support` | text |  |  |
| `review_notes` | text |  |  |
| `outcome` | char (20) |  | One of: in_progress, improved, extended, not_improved |

### Trainer

Table `performance_trainer`, address `/api/r/trainers/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (120) | yes |  |
| `employee` | link to Employee |  |  |
| `vendor` | char (150) |  |  |
| `expertise` | char (250) |  |  |
| `phone` | char (20) |  |  |

### Course

Table `performance_course`, address `/api/r/courses/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | char (30) | yes |  |
| `name` | char (150) | yes |  |
| `kind` | char (20) |  | One of: classroom, online, on_the_job |
| `category` | char (20) |  | One of: safety, compliance, technical, behavioural, induction |
| `description` | text |  |  |
| `hours` | decimal (8,2) |  |  |
| `mandatory` | boolean |  |  |
| `applies_to` | json |  | Conditions on the employee, for mandatory courses. |
| `validity_months` | positiveinteger |  | 0 means the certificate does not expire. |
| `pass_percent` | positiveinteger |  |  |
| `skill` | link to Skill |  |  |
| `active` | boolean |  |  |

### Lesson

Table `performance_lesson`, address `/api/r/lessons/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `course` | link to Course | yes |  |
| `order` | positiveinteger |  |  |
| `title` | char (150) | yes |  |
| `body` | text |  |  |
| `video_url` | char (200) |  |  |
| `file` | link to Document |  |  |

### Question

Table `performance_question`, address `/api/r/questions/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `course` | link to Course | yes |  |
| `text` | text | yes |  |
| `options` | json |  |  |
| `answer` | positivesmallinteger | yes | Position of the right option, starting at 0. |

### TrainingSession

Table `performance_trainingsession`, address `/api/r/training-sessions/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `course` | link to Course | yes |  |
| `company` | link to Company |  |  |
| `site` | link to Site |  |  |
| `trainer` | link to Trainer |  |  |
| `start` | date | yes |  |
| `end` | date | yes |  |
| `place` | char (200) |  |  |
| `seats` | positiveinteger |  |  |
| `budget` | decimal (14,2) |  |  |
| `actual_cost` | decimal (14,2) |  |  |
| `status` | char (20) |  | One of: planned, completed, cancelled |

### Enrolment

Table `performance_enrolment`, address `/api/r/enrolments/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `course` | link to Course | yes |  |
| `session` | link to TrainingSession |  |  |
| `due` | date |  |  |
| `attended` | boolean |  |  |
| `lessons_done` | json |  |  |
| `pre_score` | decimal (8,2) |  |  |
| `post_score` | decimal (8,2) |  |  |
| `feedback_rating` | positivesmallinteger |  |  |
| `feedback` | text |  |  |
| `effectiveness` | positivesmallinteger |  | Manager's rating three months later, 1 to 5. |
| `completed_on` | date |  |  |
| `expires_on` | date |  |  |
| `certificate_number` | char (40) |  |  |

### Skill

Table `performance_skill`, address `/api/r/skills/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (120) | yes |  |
| `kind` | char (20) |  | One of: technical, behavioural |

### CompetencyRequirement

Table `performance_competencyrequirement`, address `/api/r/competency-requirements/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `designation` | link to Designation | yes |  |
| `skill` | link to Skill | yes |  |
| `level` | positivesmallinteger |  | 1 to 5 |

### EmployeeSkill

Table `performance_employeeskill`, address `/api/r/employee-skills/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `skill` | link to Skill | yes |  |
| `level` | positivesmallinteger |  | 1 to 5 |
| `assessed_on` | date |  |  |
| `verified` | boolean |  |  |

### Certification

Table `performance_certification`, address `/api/r/certifications/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `name` | char (150) | yes |  |
| `issuer` | char (150) |  |  |
| `number` | char (80) |  |  |
| `issued_on` | date | yes |  |
| `expires_on` | date |  |  |
| `file` | link to Document |  |  |

### CareerPath

Table `performance_careerpath`, address `/api/r/career-paths/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (150) | yes |  |
| `from_designation` | link to Designation | yes |  |
| `to_designation` | link to Designation | yes |  |
| `min_service_months` | positiveinteger |  |  |
| `min_rating` | decimal (3,1) |  |  |
| `notes` | text |  |  |

### DevelopmentPlan

Table `performance_developmentplan`, address `/api/r/development-plans/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `goal` | char (250) | yes |  |
| `skill` | link to Skill |  |  |
| `actions` | text | yes |  |
| `due` | date |  |  |
| `status` | char (20) |  | One of: planned, in_progress, done |

### TalentReview

Table `performance_talentreview`, address `/api/r/talent-reviews/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `reviewed_on` | date |  |  |
| `performance` | positivesmallinteger | yes | 1 low, 2 medium, 3 high |
| `potential` | positivesmallinteger | yes | 1 low, 2 medium, 3 high |
| `high_potential` | boolean |  |  |
| `flight_risk` | char (10) |  | One of: low, medium, high |
| `retention_action` | text |  |  |

### Successor

Table `performance_successor`, address `/api/r/successors/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `position` | link to Position | yes |  |
| `employee` | link to Employee | yes |  |
| `readiness` | char (20) | yes | One of: now, 1_year, 2_years |
| `rank` | positivesmallinteger |  |  |
| `gaps` | text |  |  |

### AwardCategory

Table `performance_awardcategory`, address `/api/r/award-categories/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (120) | yes |  |
| `frequency` | char (20) |  | One of: monthly, quarterly, annual |
| `criteria` | json |  | A list of criterion and weight. Weights add up to 100. |
| `department` | link to Department |  |  |
| `reward_amount` | decimal (14,2) |  |  |
| `active` | boolean |  |  |

### AwardNomination

Table `performance_awardnomination`, address `/api/r/award-nominations/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `category` | link to AwardCategory | yes |  |
| `employee` | link to Employee | yes |  |
| `nominated_by` | link to Employee |  |  |
| `period` | char (30) | yes |  |
| `reason` | text | yes |  |
| `evidence` | link to Document |  |  |
| `score` | decimal (8,2) |  |  |
| `announced_at` | datetime |  |  |

### AwardScore

Table `performance_awardscore`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `nomination` | link to AwardNomination | yes |  |
| `judge` | link to Employee | yes |  |
| `scores` | json |  |  |
| `comment` | text |  |  |

## Engagement

```mermaid
erDiagram
  Document |o--o{ Announcement : attachment
  Announcement ||--o{ Acknowledgement : announcement
  Employee ||--o{ Acknowledgement : employee
  Survey ||--o{ SurveyResponse : survey
  Employee |o--o{ SurveyResponse : employee
  Company |o--o{ SurveyResponse : company
  Survey ||--o{ SurveyParticipation : survey
  Employee ||--o{ SurveyParticipation : employee
  Employee ||--o{ Suggestion : employee
  Event ||--o{ EventRsvp : event
  Employee ||--o{ EventRsvp : employee
```

### Announcement

Table `engagement_announcement`, address `/api/r/announcements/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | char (200) | yes |  |
| `kind` | char (20) |  | One of: circular, announcement, broadcast, celebration, award |
| `body` | text | yes |  |
| `publish_on` | date |  |  |
| `expires_on` | date |  |  |
| `needs_acknowledgement` | boolean |  |  |
| `attachment` | link to Document |  |  |
| `published` | boolean |  |  |
| `companies` | list of Company |  |  |
| `sites` | list of Site |  |  |
| `departments` | list of Department |  |  |

### Acknowledgement

Table `engagement_acknowledgement`, address `/api/r/acknowledgements/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `announcement` | link to Announcement | yes |  |
| `employee` | link to Employee | yes |  |

### Survey

Table `engagement_survey`, address `/api/r/surveys/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | char (200) | yes |  |
| `kind` | char (20) |  | One of: engagement, satisfaction, pulse, exit |
| `intro` | text |  |  |
| `questions` | json |  | A list of key, text, type (scale, choice or text) and options. |
| `anonymous` | boolean |  |  |
| `opens_on` | date | yes |  |
| `closes_on` | date | yes |  |
| `status` | char (20) |  | One of: draft, open, closed |
| `companies` | list of Company |  |  |
| `sites` | list of Site |  |  |
| `departments` | list of Department |  |  |

### SurveyResponse

Table `engagement_surveyresponse`. For an anonymous survey the employee is not stored; only SurveyParticipation records who answered.

| Field | Type | Required | Notes |
|---|---|---|---|
| `survey` | link to Survey | yes |  |
| `employee` | link to Employee |  |  |
| `company` | link to Company |  |  |
| `answers` | json |  |  |
| `submitted_on` | date |  |  |

### SurveyParticipation

Table `engagement_surveyparticipation`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `survey` | link to Survey | yes |  |
| `employee` | link to Employee | yes |  |

### Suggestion

Table `engagement_suggestion`, address `/api/r/suggestions/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `title` | char (200) | yes |  |
| `body` | text | yes |  |
| `category` | char (20) |  | One of: safety, cost, process, workplace, other |
| `status` | char (20) |  | One of: new, under_review, accepted, implemented, declined |
| `reply` | text |  |  |

### Event

Table `engagement_event`, address `/api/r/events/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | char (200) | yes |  |
| `description` | text |  |  |
| `starts_at` | datetime | yes |  |
| `place` | char (200) |  |  |
| `capacity` | positiveinteger |  |  |
| `companies` | list of Company |  |  |
| `sites` | list of Site |  |  |
| `departments` | list of Department |  |  |

### EventRsvp

Table `engagement_eventrsvp`, address `/api/r/event-rsvps/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `event` | link to Event | yes |  |
| `employee` | link to Employee | yes |  |
| `going` | boolean |  |  |
| `attended` | boolean |  |  |

### Article

Table `engagement_article`, address `/api/r/articles/`. HR knowledge base.

| Field | Type | Required | Notes |
|---|---|---|---|
| `title` | char (200) | yes |  |
| `category` | char (60) |  |  |
| `body` | text | yes |  |
| `language` | char (5) |  | One of: en, ta, hi |
| `published` | boolean |  |  |

## Relations

```mermaid
erDiagram
  Role |o--o{ TicketCategory : owner_role
  User |o--o{ TicketCategory : owner
  Employee ||--o{ Ticket : employee
  TicketCategory ||--o{ Ticket : category
  User |o--o{ Ticket : assignee
  Document |o--o{ Ticket : attachment
  Ticket ||--o{ TicketMessage : ticket
  Document |o--o{ TicketMessage : attachment
  Employee |o--o{ Case : raised_by
  Employee |o--o{ Case : about
  User |o--o{ Case : investigator
  User |o--o{ Case : decided_by
  Case ||--o{ CaseEntry : case
  Document |o--o{ CaseEntry : file
  Case ||--o{ CaseNotice : case
  Employee ||--o{ CaseNotice : employee
  Letter |o--o{ CaseNotice : letter
```

### TicketCategory

Table `relations_ticketcategory`, address `/api/r/ticket-categories/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | char (80) | yes |  |
| `area` | char (20) |  | One of: payroll, attendance, leave, documents, benefits, it, other |
| `owner_role` | link to Role |  |  |
| `owner` | link to User |  |  |
| `respond_hours` | positiveinteger |  |  |
| `resolve_hours` | positiveinteger |  |  |

### Ticket

Table `relations_ticket`, address `/api/r/tickets/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `employee` | link to Employee | yes |  |
| `category` | link to TicketCategory | yes |  |
| `subject` | char (200) | yes |  |
| `description` | text | yes |  |
| `priority` | char (10) |  | One of: low, normal, high |
| `status` | char (20) |  | One of: open, in_progress, waiting, resolved, closed |
| `assignee` | link to User |  |  |
| `attachment` | link to Document |  |  |
| `respond_by` | datetime |  |  |
| `resolve_by` | datetime |  |  |
| `first_response_at` | datetime |  |  |
| `resolved_at` | datetime |  |  |
| `escalated_at` | datetime |  |  |
| `rating` | positivesmallinteger |  |  |

### TicketMessage

Table `relations_ticketmessage`, address `/api/r/ticket-messages/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `ticket` | link to Ticket | yes |  |
| `body` | text | yes |  |
| `internal` | boolean |  | Only HR sees this note. |
| `attachment` | link to Document |  |  |

### Case

Table `relations_case`, address `/api/r/cases/`. Grievances, workplace complaints and disciplinary cases. Visible only to the person who raised a grievance, the assigned investigator and the HR head.

| Field | Type | Required | Notes |
|---|---|---|---|
| `kind` | char (20) |  | One of: grievance, complaint, disciplinary |
| `title` | char (200) | yes |  |
| `description` | text | yes |  |
| `raised_by` | link to Employee |  |  |
| `about` | link to Employee |  |  |
| `investigator` | link to User |  |  |
| `status` | char (20) |  | One of: open, investigating, decided, appealed, closed |
| `incident_on` | date |  |  |
| `due` | date |  |  |
| `decision` | text |  |  |
| `action` | char (20) |  | One of: none, counselling, warning, suspension, termination, other |
| `decided_by` | link to User |  |  |
| `decided_on` | date |  |  |
| `appeal` | text |  |  |
| `appeal_outcome` | text |  |  |
| `closed_on` | date |  |  |
| `acknowledged_at` | datetime |  |  |

### CaseEntry

Table `relations_caseentry`, address `/api/r/case-entries/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `case` | link to Case | yes |  |
| `kind` | char (20) | yes | One of: evidence, statement, finding, show_cause, warning, response, note |
| `body` | text | yes |  |
| `file` | link to Document |  |  |
| `respond_by` | date |  |  |

### CaseNotice

Table `relations_casenotice`, address `/api/r/case-notices/`. What the person a disciplinary case is about receives. It shows the notice, never the case file.

| Field | Type | Required | Notes |
|---|---|---|---|
| `case` | link to Case | yes |  |
| `employee` | link to Employee | yes |  |
| `kind` | char (20) | yes | One of: show_cause, warning, decision |
| `body` | text | yes |  |
| `letter` | link to Letter |  |  |
| `respond_by` | date |  |  |
| `response` | text |  |  |
| `responded_at` | datetime |  |  |

## Separation

```mermaid
erDiagram
  Employee ||--o{ ExitCase : employee
```

### ExitCase

Table `separation_exitcase`, address `/api/r/exits/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `employee` | link to Employee | yes |  |
| `kind` | char (20) |  | One of: resignation, retirement, termination, contract_expiry, death, abandonment, redundancy |
| `notice_given_on` | date |  |  |
| `notice_days` | positiveinteger |  |  |
| `requested_last_day` | date |  |  |
| `last_day` | date |  | Confirmed last working day. |
| `waive_shortfall` | boolean |  | Do not recover pay for unserved notice. |
| `reason` | char (30) |  | One of: better_opportunity, compensation, manager, relocation, health, family, studies, work_conditions, retirement, other |
| `details` | text |  |  |
| `withdrawal_requested` | boolean |  |  |
| `retention_offer` | text |  |  |
| `retention_outcome` | char (20) |  | One of: not_held, retained, leaving |
| `interview` | json |  |  |
| `interview_on` | date |  |  |
| `access_revoked_at` | datetime |  |  |
| `completed_on` | date |  |  |

## Policies

```mermaid
erDiagram
  Policy ||--o{ PolicyAcknowledgement : policy
  Employee ||--o{ PolicyAcknowledgement : employee
```

### Policy

Table `policies_policy`, address `/api/r/policies/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `status` | char (20) |  | One of: draft, pending, approved, returned, rejected, withdrawn, cancelled |
| `code` | char (30) | yes |  |
| `title` | char (200) | yes |  |
| `category` | char (60) |  |  |
| `version` | positiveinteger |  |  |
| `summary` | text |  |  |
| `body` | text | yes | Use # for headings. Answers from the assistant cite these headings. |
| `change_note` | text |  |  |
| `effective_from` | date | yes |  |
| `review_on` | date |  |  |
| `needs_acknowledgement` | boolean |  |  |
| `acknowledge_days` | positiveinteger |  |  |
| `published` | boolean |  |  |
| `published_at` | datetime |  |  |
| `superseded` | boolean |  |  |
| `companies` | list of Company |  |  |
| `sites` | list of Site |  |  |
| `departments` | list of Department |  |  |

### PolicyAcknowledgement

Table `policies_policyacknowledgement`, address `/api/r/policy-acknowledgements/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `policy` | link to Policy | yes |  |
| `employee` | link to Employee | yes |  |
| `at` | datetime |  |  |
| `ip` | char (45) |  |  |

## Analytics

```mermaid
erDiagram
  Company |o--o{ KpiSnapshot : company
```

### KpiSnapshot

Table `analytics_kpisnapshot`. One KPI for one month, so trends survive later corrections.

| Field | Type | Required | Notes |
|---|---|---|---|
| `kpi` | char (60) | yes |  |
| `month` | date | yes |  |
| `company` | link to Company |  |  |
| `value` | decimal (16,2) |  |  |

## Ai

```mermaid
erDiagram
  User |o--o{ AiKey : user
  AiKey |o--o{ AiFeature : key
  User |o--o{ AiUsage : user
  User ||--o{ Conversation : user
  Ticket |o--o{ Conversation : ticket
  Conversation ||--o{ Message : conversation
  User ||--o{ Summary : user
  Document ||--o{ OcrJob : document
```

### AiKey

Table `ai_aikey`, address `/api/r/ai-keys/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `provider` | char (20) | yes | One of: anthropic, openai, gemini, compatible |
| `name` | char (80) | yes |  |
| `user` | link to User |  | Empty for the company key. |
| `secret` | encrypted text | yes |  |
| `base_url` | char (200) |  |  |
| `active` | boolean |  |  |
| `last_tested` | datetime |  |  |
| `last_result` | char (250) |  |  |

### AiFeature

Table `ai_aifeature`, address `/api/r/ai-features/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `feature` | char (20) | yes | One of: chat, summary, resume, job_text, exam, report, ocr, checks, embedding |
| `key` | link to AiKey |  |  |
| `model` | char (120) |  |  |
| `enabled` | boolean |  |  |
| `monthly_calls` | positiveinteger |  |  |
| `monthly_tokens` | positivebiginteger |  |  |

### AiUsage

Table `ai_aiusage`, address `/api/r/ai-usage/`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `at` | datetime |  |  |
| `user` | link to User |  |  |
| `feature` | char (20) | yes |  |
| `provider` | char (20) | yes |  |
| `model` | char (120) | yes |  |
| `tokens_in` | positiveinteger |  |  |
| `tokens_out` | positiveinteger |  |  |
| `ok` | boolean |  |  |
| `error` | char (250) |  |  |
| `ms` | positiveinteger |  |  |

### Chunk

Table `ai_chunk`. A section of a policy, circular or article, with who may read it stored beside the text.

| Field | Type | Required | Notes |
|---|---|---|---|
| `source` | char (40) | yes |  |
| `source_id` | biginteger | yes |  |
| `title` | char (250) | yes |  |
| `section` | char (250) |  |  |
| `text` | text | yes |  |
| `roles` | json |  |  |
| `companies` | json |  |  |
| `sites` | json |  |  |
| `departments` | json |  |  |
| `embedding` | vector |  |  |
| `embedding_model` | char (60) |  |  |

### Conversation

Table `ai_conversation`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `user` | link to User | yes |  |
| `title` | char (150) |  |  |
| `ticket` | link to Ticket |  |  |

### Message

Table `ai_message`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `conversation` | link to Conversation | yes |  |
| `role` | char (10) | yes |  |
| `text` | text | yes |  |
| `data` | json |  |  |
| `at` | datetime |  |  |

### Summary

Table `ai_summary`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `resource` | char (80) | yes |  |
| `object_id` | char (60) | yes |  |
| `text` | text | yes |  |
| `model` | char (120) | yes |  |
| `user` | link to User | yes |  |

### OcrJob

Table `ai_ocrjob`. 

| Field | Type | Required | Notes |
|---|---|---|---|
| `document` | link to Document | yes |  |
| `kind` | char (20) | yes | One of: resume, identity, education, bill, form |
| `adapter` | char (20) | yes |  |
| `text` | text |  |  |
| `extracted` | json |  |  |
| `corrected` | json |  |  |
| `status` | char (20) |  | One of: to_review, saved, failed |
| `error` | char (250) |  |  |
