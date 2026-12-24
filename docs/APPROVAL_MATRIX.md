# Approval matrix

<!-- Made by `python manage.py make_docs`. Change the code, not this file. -->


These are the starting rules. The HR head and the system administrator change them under **Approval flows**: steps, approvers, amounts, time limits, and separate rules for one company. A change applies to new requests.

Steps run from left to right. The hours are the time limit of the step.

| Request | Step 1 | Step 2 | Step 3 | Step 4 |
|---|---|---|---|---|
| Manpower requisition | Department head (48 h) | HR executive (48 h) | Payroll and finance (48 h) | Management (120 h) |
| Headcount plan | HR head (72 h) | Management (120 h) | – | – |
| Job offer | HR head (24 h) | Management, only if over budget above 0 (48 h) | – | – |
| Profile correction | HR executive (72 h) | – | – | – |
| Employee movement | Manager (48 h) | HR head (72 h) | – | – |
| Probation review | HR executive (72 h) | – | – | – |
| Contract | HR head (72 h) | – | – | – |
| Attendance correction | Manager (48 h) | – | – | – |
| On duty, home or gate pass | Manager (24 h) | – | – | – |
| Shift change or swap | Manager (24 h) | – | – | – |
| Overtime | Manager (48 h) | HR executive, only if hours above 4 (48 h) | – | – |
| Leave | Manager (48 h) | HR executive, only if days above 10 (48 h) | – | – |
| Leave encashment | HR executive (72 h) | – | – | – |
| Contractor bill | HR head (72 h) | – | – | – |
| Pay adjustment | HR head (48 h) | – | – | – |
| Loan or advance | Manager (48 h) | Payroll and finance (48 h) | HR head, only if amount above 50000 (72 h) | – |
| Expense claim | Manager (48 h) | Payroll and finance (72 h) | – | – |
| Travel | Manager (48 h) | Payroll and finance, only if advance requested above 0 (48 h) | – | – |
| Tax declaration | Payroll and finance (120 h) | – | – | – |
| Training | Manager (72 h) | – | – | – |
| Award | HR head (120 h) | – | – | – |
| Exit | Manager (48 h) | HR executive (72 h) | – | – |
| HR policy | HR head (120 h) | – | – | – |
| Custom form (needs approval is yes) | Manager (72 h) | – | – | – |

## Rules for every request

- Nobody approves their own request. It goes to their manager or the HR head instead.
- An approver who has left is replaced by the next person above.
- When an approver is on leave, their manager can also act, unless the approver named a delegate.
- After the time limit, the HR head can also act on steps of other roles. On any other step, the approver's own manager can.
- An approver can approve, return or reject. Every decision is kept with name, time and comment.

## Approvals with a second person

| Record | Prepared by | Approved by | Rule |
|---|---|---|---|
| Payroll run | Payroll and finance or HR head | Payroll and finance or HR head | Never the person who prepared it |
| Final settlement | Payroll and finance or HR head | Payroll and finance or HR head | Never the person who prepared it |
| Appraisal | Manager | HR head | After the reviews and calibration |
