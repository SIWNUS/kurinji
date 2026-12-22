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
