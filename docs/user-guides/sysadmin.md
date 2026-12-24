# Guide for: System admin

<!-- Made by `python manage.py make_docs`. Change the code, not this file. -->


Users, settings and integrations only

The same help is on every screen under the question mark, where “Show me” points at the real buttons.

## First steps

- Take the two-minute tour
- Turn on two-step sign-in
- Create accounts
- Add companies and sites
- Connect other systems
- Connect the gate cameras, if you use them
- Add an AI key, if you want AI features

## Overview: Today

### System status

Accounts, connections and background jobs. This role does not see pay or personal records.

1. Look at failures first.
2. Give each new user a role.
3. Ask people with sensitive roles to turn on two-step sign-in.

**Good to know**

- Giving a role without choosing companies or sites gives no access for roles that need them.

### Approvals

Every request that waits for your decision, whatever its kind.

1. Read the summary. Open the full record if you need more.
2. Approve, or send it back with a comment so that the person can change it.
3. Choose several and approve them together.

**Good to know**

- “Send back” lets the person correct the request. “Reject” ends it.
- Requests with a number to fill in, such as an approved amount, must be decided one at a time.

### Tasks

Checklist work given to you, such as joining and clearance steps.

1. Open a task to read what is needed.
2. Mark it done, or skip it with a reason.

**Good to know**

- A clearance task stops a final settlement until it is done.

## People: Staff records

### Org chart

Who reports to whom.

1. Press the number beside a person to open their team.
2. Choose “My line” to see only your managers and reports.

**Good to know**

- A person without a manager appears at the top. Fix it with a movement.

## People: Assets

### Assets

Lists assets you have access to. Press a row to open it.

## Time and attendance: Gate and devices

### Registered phones

Lists shared phones you have access to. Press a row to open it.

### Cameras

Attendance from the cameras at the gate, by face.

1. Add the camera with the RTSP address from its manual, then press “Test the camera”.
2. Register workers on the shared phone after the camera is added. They agree to cameras at the same time.
3. Watch the live picture once at a busy hour and see that names appear.

**Good to know**

- Mount it at face height, 1 to 3 metres from where people walk, with light on the face and not behind it.
- Only workers who agreed to cameras are recognised. Pictures of anybody else are not kept.
- Put up a notice at the gate that says cameras record attendance.
- Keep the shared phone ready for when a camera has no picture.

## Administration: Organisation

### Companies and sites

Everything a company needs before it can start.

1. Work from the top of the page.
2. Type records in, or use Excel.
3. Come back at any time; the counts show what is there.

**Good to know**

- Add companies, sites and departments before employees, because the employee file refers to them.

### Import from Excel

Bring existing data in, with a check before anything is saved.

1. Choose what you import and download the template, or use your own file.
2. Match the columns.
3. Check the file. Fix the rows with a problem, or leave them out.
4. Save.

**Good to know**

- Choose the right date order: 05/04/2026 is 5 April in India.
- The same code twice in one file stops both rows. Keep the right one.
- Importing again updates the same records. It makes no copies.

## Administration: Users and access

### Users

Accounts that can sign in.

1. Create accounts for employees who do not have one.
2. Give each account its roles, with the companies or sites it covers.
3. Reset a password or two-step sign-in when somebody is locked out.

**Good to know**

- Every employee already has the Employee role.

### Roles

Lists roles you have access to. Press a row to open it.

### Permissions

What each role can see and do.

1. Choose a role.
2. Set each action to nobody, own, team, site, their companies, or all.

**Good to know**

- Only the HR head can give wider access to pay, bank, ID and case records.
- A change applies at once to everybody with the role.

### Audit log

Lists audit log you have access to. Press a row to open it.

## Administration: Rules

### Workflows

Who approves each kind of request.

1. Open a flow to see its steps.
2. Add conditions, for example an amount above 50,000.
3. Set how many hours each step may take and who is told next.

**Good to know**

- Requests already on the way keep the flow they started with.
- Two flows can fit one request. The one with the higher priority is used.

### Automation rules

Reminders and actions the system does by itself.

1. Switch a rule on or off.
2. Change its timing, conditions, people and message.
3. Open “What was done” to see each time it ran.

**Good to know**

- Try a message on yourself first: choose one person as the recipient.

### Settings

Lists settings you have access to. Press a row to open it.

### Help guides

Lists help guides you have access to. Press a row to open it.

## Administration: Connections

### Integrations

Connections to other systems.

1. Press “Set up”, fill in the details from your provider, then save and test.
2. Read the log if something fails. Failed messages are tried again.

**Good to know**

- “Not connected” means nothing is sent.

### Integration log

Lists integration logs you have access to. Press a row to open it.

### AI settings

Your own AI keys, the model for each feature, and limits.

1. Add a key and test it.
2. Choose a key and model for each feature.
3. Set monthly limits.

**Good to know**

- Everything outside AI works without a key.
- Allow outside reading of pictures only after you have told your employees.
