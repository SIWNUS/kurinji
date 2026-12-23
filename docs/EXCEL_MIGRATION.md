# Moving from Excel

Only screens and Excel files are needed. A test builds a company this way from an empty database (`tests/test_journeys.py`).

## Order

Later files refer to earlier ones by code or name.

| Step | Import | Notes |
|---|---|---|
| 1 | Companies, sites, departments, grades, designations, cost centres | Or use **Setup** for the first company. The site's state decides professional tax, welfare fund and minimum wage |
| 2 | Holiday calendars, holidays, shifts, pay cycles | Corporate 26th to 25th and site 1st to last day are both ready |
| 3 | Leave types and policies, salary components, structures and structure lines | Check carry-forward and sandwich settings per policy |
| 4 | **Employees** | Include managers in the same file; order does not matter |
| 5 | Shift assignments, contracts, family, nominees | |
| 6 | Opening leave balances (Leave ledger) | One row per person and leave type, kind “opening” |
| 7 | Salaries | One row per salary period; earlier periods can be included |
| 8 | Loans | Enter the balance still open, not the original amount |
| 9 | Attendance history | As punches (recalculated) or as day status (kept as it is) |
| 10 | Users and roles | People without email sign in with their worker code |

## Each file

1. **Import**, choose the kind, and download the template, or use your own file.
2. Match the columns. Known names are matched for you (“Emp Code”, “DOJ”).
3. Choose day-first or month-first dates.
4. **Check the file.** Nothing is saved. Every problem is listed with row, column, your value and what to do.
5. Correct the file and upload it again, or leave out the rows with problems.
6. **Save.** Bringing the same file in again changes records and makes no copies, because rows are matched by code.

## Usual problems

| In the file | What happens |
|---|---|
| `05/04/26`, `5-Apr-2026`, `5th April 2026`, Excel dates | All read as 5 April 2026 with day-first |
| `2026-13-45` | Reported; the row is not saved |
| Same code twice | The second row is reported |
| Leading zeros lost (`00123` became `123`) | Format the column as text in Excel before filling it |
| Site or department not found | Reported with the name; add it first or correct the spelling |
| Full Aadhaar numbers | Only the last four digits are kept |
| No email or phone | Fine for workers |

## After the import

- Build a report on employees with the filter “is empty” to find people without a manager, category or joining date. The first simulated payroll run lists missing salaries, bank accounts and numbers.
- Compare headcount and total salary per site with your old sheets, using **Reports**.
- Run one past month as a simulation and compare every payslip with the old payroll. Do this for two months before going live.
- Keep the original files. One import can have up to 20,000 rows; split larger ones.
