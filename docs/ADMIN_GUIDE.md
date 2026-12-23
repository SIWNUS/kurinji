# Administrator's guide

What each screen does is explained on the screen itself (question mark, top right) and in the [user guides](user-guides/README.md). This guide is about running the whole.

## First week

1. Create a second system administrator and a **second HR head**. Nobody can change their own roles, and a grievance about the only HR head would have nobody to handle it.
2. Turn on two-step sign-in for administrators, HR and payroll.
3. Follow [Moving from Excel](EXCEL_MIGRATION.md).
4. Let a payroll professional go through **Statutory rules** and fill in “verified by”. See [the list](STATUTORY_VALUES.md).
5. Read the letter templates with your lawyer; change them under **Letter templates**.
6. Check **Workflows** (who approves what) and **Automation** (reminders).
7. Try each role in **Practice mode**. It uses separate invented data and cannot touch live records.

## Roles and reach

A person may hold several roles and switches between them at the top. A role is given with companies and sites; leaving the sites empty means every site of those companies. Change what a role may do under **Permissions**: the reach is own, team, site, assigned or all. Salary, bank, ID and case permissions can never be given to the system administrator role, and only an HR head can widen them for others.

When somebody leaves, their account is turned off after the last working day and their approvals move on.

## Approvals

A step can go to the manager, department head, a role or a named person, with conditions (for example, amount above ₹50,000), a time limit and an escalation. A change to a workflow applies to new requests. If a request seems stuck, open it: it shows who has it and since when. An HR head can add a delegation for the approver, and the request then also goes to the delegate.

## Automation

Each rule has a trigger, condition, recipients, action and timing. **Automation runs** shows what a rule did. Turn a rule off instead of deleting it.

## Statutory rules

Never edit an old value: add a new row with its start date, source and who checked it. Runs use the value of their own period, so old payslips stay right.

## Payroll

The person who prepares a run cannot approve it, so payroll needs two people. After locking, corrections are paid or recovered in the next run.

## Shared site phones

The supervisor opens **Shared phone** on the phone, chooses the site and starts it. The supervisor is then signed out, and the phone can only record punches. If a phone is lost, turn it off under **Shared phones**. The phone asks people to turn their head a little to one side, so that nobody can hold up a photograph. If the turn is not seen twice, the punch goes to **Uncertain matches**. Where queues matter more, switch it off under **Settings**, `face-turn`. Workers must consent before a face is stored; those who refuse use code and photo. Deleting a face takes effect at once.

## Gate cameras

Any network camera or recorder with an RTSP stream (H.264 or H.265) can record attendance by face.

1. Open **Cameras** and press **Add a camera**. Choose the site and type the RTSP address from the camera's manual, for example `rtsp://name:password@192.168.1.20:554/stream1`. The password is moved to an encrypted place and never shown again.
2. Choose the direction. Two cameras, one for people coming in and one for people going out, give the best record. With one camera for both ways, the first time a person is seen counts as in and the last as out; passing it in between is never a break.
3. Press **Test the camera**. It reports the picture size and how large the faces are.
4. Register workers on the shared phone **after** the camera is added. The consent text then includes cameras. Anyone registered earlier must agree again before a camera recognises them.
5. Watch the live picture at a busy hour. Each viewing is written to the audit log.

**Where to put it:** at face height or slightly above, 1 to 3 metres from where people walk, with light on the face and not behind it. A face must be at least 80 pixels wide in a picture of 1280 pixels.

**What happens:** a person is recorded after being recognised in three pictures within six seconds, and again only after the set number of minutes. Unclear matches go to **Uncertain matches** for the supervisor. Nothing is kept about people who are not recognised. If a camera has no picture for five minutes, the supervisor and HR are told. People who pass while it is down are not recorded, so keep the shared phone at the gate.

A camera is easier to fool than the shared phone, because it cannot ask for a head turn. Look at the photos of the punches now and then.

Put up a notice at the gate. Ask a lawyer to check the consent text and the notice before the first use.

## Privacy

- **Data requests**: export, correct or erase one person's data. What the law says must be kept stays until its period ends.
- **Retention**: how long each kind is kept. Check the periods with your adviser.
- **Audit**: who changed what, from where. It cannot be edited.
- Faces, bank, PAN and UAN are encrypted. Only the last four Aadhaar digits are ever stored.

## Help texts

Change help for any screen under **Help guides**, by role if needed. The assistant uses the same texts. Policies become searchable when published.

## When something is wrong

| Sign | Look at |
|---|---|
| No email arrives | `.env` mail settings; then the server's log |
| A job is not on a board | **Integrations**, the connector's log |
| Reminders do not come | Are `worker` and `beat` running? See the [deployment guide](DEPLOYMENT.md) |
| Somebody cannot see a record | Their roles, companies and sites; then the permission's reach |
| A worker shows as absent | A missing in or out punch; correct it under **Corrections** |
| A run cannot be locked | **Exceptions** lists what stops it |
