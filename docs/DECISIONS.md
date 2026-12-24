# Decisions

One line each: what was unclear, and what was chosen.

## Attendance, leave and shifts
- A single missing punch counts as absent until it is corrected. It is flagged, never guessed.
- Working time is first in to last out, less time punched out. The shift's break is taken off when no break was punched, except on half-day leave.
- Daily-wage workers are paid for holidays but not for their weekly day off.
- The leave year starts in January. Change it in Settings, key `leave-year`.
- An employee can cancel approved leave only while it is still in the future. HR can cancel it later.
- Attendance imported as a status only, without punches, is stored as final history.

## Payroll
- The tax year and the statutory month follow the last day of the pay period.
- One-off taxable pay is spread over the remaining months of the tax year.
- Days that have not happened when payroll runs count as worked. If they turn out unpaid, the difference is recovered as an arrear.
- When someone moves between pay cycles, days already paid are left out and days no run covered are added as an arrear line.
- A joiner entered after the run was locked is paid for the missed days in the next run.
- Deductions stop at the legal limit; the rest carries over to the next run. Statutory deductions come first, loans last.
- Pay for the final days is stored as a locked payroll run of kind “settlement”, so statutory returns include it.
- Tax proofs replace declared amounts from January.
- Contract workers are paid by their contractor, so they are outside payroll and appraisals.
- The automation rule “Lock payroll when it is approved” locks the run. Whoever prepared a run can never approve it.
- The PF ceiling change on 17 September 2026 is applied by days, in one return.

## Access and privacy
- Another admin must change your own roles. The system admin role can never be given salary, bank, ID or case permissions.
- The person a grievance or disciplinary case is about sees only the notices sent to them, never the case.
- Survey results are hidden until five people have answered. The giver of peer feedback is hidden from the person reviewed.
- Accounts are turned off after the last working day, whether or not the settlement is finished.
- Scheduled reports run with the recipient's permissions and are delivered inside the system.
- Salary letters are hidden from staff who have no salary permission.

## AI and integrations
- No AI model name is written into the code. The admin chooses from the provider's own list.
- Without an AI key the assistant shows matching document sections instead of a written answer.
- ID numbers, bank details, phone numbers, email and postal addresses are removed before text goes to a provider. Amounts are not.
- A connector shows “Connected” only after its test has passed.

## Product
- The product is called Kurinji. The demo companies (Veldra Group) are invented.
- The demo data is created without sending any mail. Its password is random unless one is given.
- The first account needs a setup code from the server's log, and becomes HR head and system administrator.

## Later choices
- Site times default to Asia/Kolkata.
- Company sign-in matches existing accounts by verified email and never creates accounts.
- Practice mode offers only the roles a person already holds. A shared phone set up in practice stays in practice.
- Only an HR head may widen access to sensitive records.
- Dashboard groups with fewer than three people are shown under “Other”.
- A repeated application gets its answer by email only, so nobody can find out who has applied.
- Registers and returns need access to the whole company.
- When several shift assignments fit, the most specific one counts.
- An import writes changed rows to the audit log one by one, and new rows as one summary.
- A requisition is approved by department head, HR, finance and management, in that order.
- An employee can name any colleague in a grievance or as feedback giver.
- Company and department goals are visible to all staff so that own goals can be linked to them.
- A scheduled report stays inside the system; only a link is sent.
- There should be at least two HR heads, so that a grievance about one can be handled.
- An agency's fee is booked as a hiring cost when its candidate joins.
- Pay components outside the CTC are added on top of it.
- The increment guide fills only an empty recommendation. The list of people eligible for promotion informs; people decide.
- Without a mail server, messages are dropped on a live installation, so that password links never reach a log.
- LinkedIn is supported from interface version 202611 only.
- One known weakness in Pillow (ImageMath) is accepted, because that part is never used and no fix exists yet.
- A camera records only workers who agreed to cameras; consent given earlier for the shared phone does not cover them.
- One camera for both ways marks a person as "seen". That opens or closes the day and is never a break.
- Camera addresses may be on the internal network, but not on the server itself or on link-local addresses. Changing the address to another machine clears the saved password.
- The design follows the Nilgiri hills and the paper attendance register: hill green, kurinji blue, marigold.
- The shared phone asks for a head turn to a random side. Without a turn it asks once more, then the supervisor decides. The phone picks the side itself, so that it also works without a connection.
- A camera judges liveness by the average of twelve seconds, so a photograph with a few good pictures is not recorded.
- Demo mode is a switch of the server (`DEMO_MODE`), off by default and not passed on by `compose.prod.yml`. It signs in only the named demo accounts, whatever is asked for.
- The demo fills its own days, so that it never looks abandoned. A few people at the sites work on rest days for the same reason.
- “Payroll cost against budget” uses the last month in which every run is finished, because half a payroll against a whole budget misleads.
- The resume check gives advice and a score. It never rejects: a link can be down, or a repository private by mistake, so “Turn down” is one press by a person, with the reasons filled in.
- A link counts as missing only after three failed looks: at once, after an hour, and a day later. A site that refuses programs (LinkedIn, robot tests, GitHub's hourly limit) is never held against anybody.
- AI must quote the resume for each requirement. The server checks that the words are there and works out the score itself. Without AI only words are compared, and that part stops at 85.
- The score is 70% fit with the job and 30% projects. A missing link limits it to 40. A project score is shown only if there are links, or if the job asks for proof of projects.
- A request above the manpower plan is refused. If no plan covers the position, the approvers are told so. A replacement takes no extra place.
- Four rounds come before an offer, in this order: online exam, online technical interview, technical discussion at the office, HR call. A job can be opened without the exam, for example for labour; the three interviews always stay.
- The exam is marked by the server against a key that a person approved. AI may draft questions, and only approved exams can be used.
- Camera and page signs during an exam (no face, two faces, page left) are only notes with a picture. A person accepts the exam or not, with a reason. Pictures are deleted after 30 days.
- Somebody who fails a round or turns our offer down cannot apply for any job of the group for three months. The person is found by email or phone. A refused attempt is told the date. Only the HR head can lift it, with a reason.
- A resume that is turned down before any round does not start the pause, because only the four rounds and a refused offer were asked for.
- The letter at joining says “selected, on probation”. It still carries the particulars that rule 6 of the OSH&WC (Central) Rules, 2026 asks for, because nobody may be employed without them.
- The appointment letter goes out by itself the day after the probation. A review that says “extend” or “end”, or an open exit, stops it, and HR is told. Cases older than a month are left to HR.
- “Full member of staff” starts when the appointment letter is signed, online or on paper with the scan uploaded. HR gets the news and can look at the scan.
- Staff records make themselves when the details, the mandatory papers and the background checks are complete. HR confirms only the arrival on the first day. The button to do it earlier stays.
- Letters copied from paper: the text reader copies words and layout, and HR confirms which words belong to one person. The original is deleted afterwards, because it is somebody's letter.
- A new font or colour does not need a new version of a letter; new words do. Issued letters never change.
- A form answer keeps the questions it was answered with, so HR can change a form at any time.
- Forms ask for the last four Aadhaar digits only. Where an official form wants the whole number, it is written on the print by hand.
- A company's own payroll rule stands before the general rule, from its date. The general rule stays visible beside it. The system does not judge whether a company's value is lawful.
- The CTC preview on the payment settings is calculated by the payroll engine itself, for an invented person who works the whole tax year.
- Only signing out removes the sign-in cookie, so that a late answer to an ended session cannot end a new one.
- Candidates can read the list of document types, and their home screen has one upload button for each missing paper.
- "Executive" in the list of dashboards is read as the HR executive. A company executive uses Management.
- A team lead sees straight reports only. A manager also sees the people below them.
- A department head sees the people of the departments they head and of the departments below, at every site, but not themselves as staff, not the managers above them, and no pay.
- An HR admin keeps papers, records, set-up and services. Pay, bank details, cases, ratings and hiring decisions stay with other roles.
- The CEO and COO share one role: totals of the whole group. Management sees totals of the companies given to it. Names appear to both only in requests that wait for their decision.
- On a running system, management accounts without a named company saw all companies before, so they keep "all companies" until somebody limits them.
- The payroll cost of a company is hidden from the CEO's comparison when it has very few people, because the total would tell somebody's pay.
- The menu is built from permissions: a main group or subgroup without a screen the role can use is not shown.
- Insurance on the first screen shows only active enrolments. A policy past its renewal date is shown as ended, so nobody relies on it.
- An insurance card opens for the covered person and for those who may see the enrolment.
