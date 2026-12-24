# Permission matrix

<!-- Made by `python manage.py make_docs`. Change the code, not this file. -->


These are the starting permissions. An administrator changes them under Permissions; the server checks every request against the current ones.

**Actions:** v view, c create, u update, d delete, a approve, x export, i import, p process.

**Reach:** own = own records; direct = only people who report straight to them; department = the departments they head; team = direct and indirect reports; site = assigned sites; assigned = assigned companies and sites; all = the whole group.

| Role | What it is for |
|---|---|
| Employee | Their own records and the directory |
| Team lead | Only the people who report straight to them: today's work, requests and skills |
| Manager | Direct and indirect reports, without salary, bank or ID data |
| Department head | Everybody in the departments they head, without salary, bank or ID data |
| Recruiter | Jobs, candidates, interviews and offers |
| HR executive | Employees in their assigned companies and sites |
| HR admin | Papers, rules, set-up and services of HR, without pay, cases, ratings or hiring decisions |
| Payroll and finance | Pay, statutory, claims, loans and settlements |
| HR head | Everything in HR, including restricted cases |
| Management | Totals and trends of the companies given to them, without personal details |
| CEO and COO | The whole group, company against company, without personal details |
| Site supervisor | Workers at their own site |
| System admin | Users, settings and integrations only |
| Candidate | Only their own application |

## ai

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| AI keys | – | – | – | – | – | – | – | – | – | – | – | – | vcud all | – |
| AI features | – | – | – | – | – | – | – | – | v all | – | – | – | vu all | – |
| AI use | – | – | – | – | – | – | – | – | v all | – | – | – | vx all | – |

## analytics

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Report definitions | – | – | vcudx own | vcudx own | vcudx own | vcudx own | vcudx own | vcudx own | vcudx all | v own | v own | vcudx own | v own | – |
| Scheduled reports | – | – | vcud own | vcud own | vcud own | vcud own | vcud own | vcud own | vcud all | v own | v own | vcud own | – | – |
| Monitoring parameters | – | – | – | – | – | v own | – | v own | vcudx all | – | v all | – | – | – |

## attendance

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Attendance policies | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Punches | v own | v direct | v team | v department | – | vxi assigned | – | – | vxi all | – | – | v site | – | – |
| Attendance | v own | v direct | vx team | vx department | – | vxpi assigned | vx assigned | vx assigned | vxpi all | – | – | vx site | – | – |
| Attendance corrections | vc own | vc direct | vc team | v department | – | vcx assigned | – | v assigned | vcx all | – | – | vc site | – | – |
| On duty, work from home and gate pass | vc own | vc direct | vc team | v department | – | vcx assigned | – | v assigned | vcx all | – | – | vc site | – | – |
| Attendance periods | – | – | – | – | – | vcp assigned | – | vcp assigned | vcp all | – | – | – | – | – |
| Face registrations | vp own | – | – | – | – | vp assigned | – | – | vp all | – | – | vp site | – | – |
| Shared phones | – | – | – | – | – | vu assigned | vu assigned | – | vud all | – | – | vu site | vud all | – |
| Cameras | – | – | – | – | – | vp assigned | vp assigned | – | vcudp all | – | – | vp site | vcudp all | – |
| Uncertain matches | – | – | – | – | – | vp assigned | – | – | vp all | – | – | vp site | – | – |

## benefits

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Benefit schemes | v own | – | – | – | – | vcuxi assigned | vcuxi assigned | v assigned | vcudxi all | – | – | – | – | – |
| Benefit enrolments | v own | – | – | – | – | vcuxi assigned | vcuxi assigned | v assigned | vcudxi all | – | – | – | – | – |
| Medical claims | vc own | – | – | – | – | vcux assigned | vcux assigned | – | vcux all | – | – | – | – | – |

## careers

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Career paths | v own | – | v team | v department | – | vcuxi assigned | – | – | vcudxi all | – | – | – | – | – |
| Development plans | vcu own | – | vcux team | vcux department | – | vcudxi assigned | – | – | vcudxip all | – | – | – | – | – |
| Talent reviews | – | – | – | – | – | vcux assigned | – | – | vcudx all | – | – | – | – | – |
| Successors | – | – | – | – | – | vcux assigned | – | – | vcudx all | – | – | – | – | – |

## claims

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Claim types | v own | – | – | – | v all | v assigned | – | vcudxi assigned | vcudxi all | – | – | – | – | – |
| Claim limits | v own | – | – | – | v all | v assigned | – | vcudxi assigned | vcudxi all | – | – | – | – | – |
| Claims | vc own | – | v team | v department | – | v assigned | – | vxp assigned | vcxp all | – | – | vc own | – | – |
| Travel requests | vc own | – | v team | v department | – | v assigned | – | vxp assigned | vcxp all | – | – | vc own | – | – |

## compensation

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Salary components | – | – | – | – | v all | v assigned | – | vcudxi assigned | vcudxi all | – | – | – | – | – |
| Salary structures | – | – | – | – | v all | v assigned | – | vcudxip assigned | vcudxip all | – | – | – | – | – |
| Structure lines | – | – | – | – | – | – | – | vcudxi assigned | vcudxi all | – | – | – | – | – |
| Salaries | v own | – | – | – | – | – | – | vcxi assigned | vcxi all | – | – | – | – | – |

## contractors

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Contractors | – | – | – | – | – | vcuxi all | v all | v all | vcudxi all | – | – | v all | – | – |
| Work orders | – | – | – | – | – | vcuxi assigned | v assigned | v assigned | vcudxi all | – | – | v site | – | – |
| Worker deployments | v own | – | – | – | – | vcuxip assigned | v assigned | v assigned | vcuxip all | – | – | vcp site | – | – |
| Contractor documents | – | – | – | – | – | vcux all | vcux all | – | vcudx all | – | – | – | – | – |
| Contractor wage statements | – | – | – | – | – | vcuxp assigned | – | vcuxp assigned | vcuxp all | – | – | – | – | – |

## contracts

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Contracts | v own | – | v team | v department | – | vcudxip assigned | v assigned | – | vcudxip all | – | – | – | – | – |

## documents

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Letter templates | – | – | – | – | v all | v assigned | vcu assigned | – | vcudi all | – | – | – | – | – |
| Letters | v own | – | – | – | v all | vp assigned | vp assigned | v assigned | vp all | – | – | – | – | v own |
| Employee documents | vc own | – | – | – | – | vcudxp assigned | vcudxp assigned | – | vcudxp all | – | – | – | – | – |
| HR policies | v own | – | – | – | – | vcudx assigned | vcudx assigned | – | vcudx all | – | – | – | – | – |
| Policy acknowledgements | v own | – | – | – | – | vx assigned | vx assigned | – | vx all | – | – | – | – | – |

## employees

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Employees | v own | v direct | v team | v department | – | vcuxip assigned | vcuxi assigned | vx assigned | vcuxip all | – | – | v site | – | – |
| Family members | vcu own | – | – | – | – | vcudxi assigned | vcudxi assigned | – | vcudxi all | – | – | – | – | – |
| Emergency contacts | vcu own | v direct | v team | v department | – | vcudxi assigned | vcudxi assigned | – | vcudxi all | – | – | v site | – | – |
| Education | vcu own | – | v team | v department | – | vcudxi assigned | vcudxi assigned | – | vcudxi all | – | – | – | – | – |
| Previous jobs | vcu own | – | v team | v department | – | vcudxi assigned | vcudxi assigned | – | vcudxi all | – | – | – | – | – |
| Nominees | vcu own | – | – | – | – | vcudxi assigned | vcudxi assigned | – | vcudxi all | – | – | – | – | – |
| Bank accounts | vc own | – | – | – | – | vcu assigned | – | vcu assigned | vcu all | – | – | – | – | – |

## engagement

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Announcements | v own | – | – | – | – | vcudx assigned | vcudx assigned | – | vcudx all | – | – | – | – | – |
| Acknowledgements | v own | – | – | – | – | vx assigned | vx assigned | – | vx all | – | – | – | – | – |
| Surveys | v own | – | – | – | – | vcudx assigned | vcudx assigned | – | vcudx all | – | – | – | – | – |
| Suggestions | vc own | – | – | – | – | vcux assigned | vcux assigned | – | vcux all | – | – | – | – | – |
| Events | v own | – | – | – | – | vcudx assigned | vcudx assigned | – | vcudx all | – | – | – | – | – |
| Event replies | v own | – | – | – | – | vux assigned | vux assigned | – | vux all | – | – | – | – | – |
| HR knowledge base | v own | – | – | – | – | vcu assigned | vcu assigned | – | vcudx all | – | – | – | – | – |

## exit

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Exits | vc own | – | v team | v department | – | vcxp assigned | v assigned | v assigned | vcxp all | – | – | – | – | – |
| Former employees | – | – | – | – | v all | vx assigned | vx assigned | – | vx all | – | – | – | – | – |

## learning

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Trainers | – | – | v team | v department | – | vcuxi assigned | – | – | vcudxi all | – | – | v site | – | – |
| Courses | v own | v direct | v team | v department | – | vcuxi assigned | v assigned | – | vcudxi all | – | – | v site | – | – |
| Lessons | v own | v direct | v team | v department | – | vcuxi assigned | – | – | vcudxi all | – | – | v site | – | – |
| Questions | – | – | – | – | – | vcuxi assigned | – | – | vcudxi all | – | – | – | – | – |
| Training sessions | v own | v direct | v team | v department | – | vcuxi assigned | v assigned | – | vcudxi all | – | – | v all | – | – |
| Training enrolments | vc own | vc direct | vcp team | vcp department | – | vcxip assigned | v assigned | – | vcxip all | – | – | vcp site | – | – |

## leave

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Holiday calendars | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Holidays | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Leave types | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Leave policies | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Leave requests | vc own | vc direct | vc team | v department | – | vcxp assigned | v assigned | v assigned | vcxp all | – | – | vc site | – | – |
| Leave ledger | v own | v direct | v team | v department | – | vcxip assigned | v assigned | v assigned | vcxip all | – | – | – | – | – |
| Leave encashments | vc own | – | v team | v department | – | vcx assigned | – | v assigned | vcx all | – | – | v site | – | – |

## loans

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Loan types | v own | – | – | – | v all | v assigned | – | vcudxi assigned | vcudxi all | – | – | – | – | – |
| Loans and advances | vc own | – | – | – | – | – | – | vcxip assigned | vcxip all | – | – | – | – | – |
| Loan ledger | v own | – | – | – | – | – | – | vx assigned | vx all | – | – | – | – | – |

## masters

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Groups | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Companies | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Business units | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| States | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Regions | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Sites | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Departments | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Bands | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Grades | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Designations | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Positions | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Employee categories | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Cost centres | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Profit centres | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Projects | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Document types | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | v all |

## movements

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Job history | v own | – | v team | v department | – | vx assigned | vx assigned | v assigned | vx all | – | – | – | – | – |
| Movements | v own | – | vc team | vc department | – | vcx assigned | v assigned | v assigned | vcxp all | – | – | – | – | – |

## offers

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Offers | – | – | – | – | vcuxp all | vp assigned | – | v assigned | vcuxp all | – | – | – | – | v own |
| Background checks | – | – | – | – | vcuxp all | vcup assigned | – | – | vcup all | – | – | – | – | – |
| Candidate documents | – | – | – | – | vcup all | vcp assigned | – | – | vcp all | – | – | – | – | vc own |

## onboarding

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Assets | – | – | – | – | – | vcuxi assigned | vcuxi assigned | – | vcudxi all | – | – | v site | vcu all | – |
| Asset allocations | v own | v direct | v team | v department | – | vcuxp assigned | vcuxp assigned | – | vcuxp all | – | – | vc site | – | – |
| Checklists | v own | v direct | v team | v department | v all | vcux assigned | vcux assigned | v assigned | vcudx all | – | – | v site | – | v own |
| Tasks | vp own | vp own | vp own | vp own | vp own | vcup assigned | vcup assigned | vp assigned | vcudp all | – | – | vp own | vp own | vp own |
| Checklist template tasks | – | – | – | – | – | v assigned | vcu assigned | – | vcudi all | – | – | – | – | – |

## payroll

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Pay cycles | – | – | – | – | v all | v assigned | – | vcudxi assigned | vcudxi all | – | – | – | – | – |
| Payroll runs | – | – | – | – | – | – | – | vcdxpa assigned | vcdxpa all | – | – | – | – | – |
| Payroll exceptions | – | – | – | – | – | – | – | vxp assigned | vxp all | – | – | – | – | – |
| Payslips | v own | – | – | – | – | – | – | vx assigned | vx all | – | – | – | – | – |
| Payslip lines | v own | – | – | – | – | – | – | vx assigned | vx all | – | – | – | – | – |
| Pay adjustments | v own | – | – | – | – | – | – | vcxi assigned | vcxi all | – | – | – | – | – |
| Salary payments | – | – | – | – | – | – | – | vxp assigned | vxp all | – | – | – | – | – |
| Accounting journals | – | – | – | – | – | – | – | vxp assigned | vxp all | – | – | – | – | – |

## performance

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Key result areas | v own | v direct | v team | v department | – | vcu assigned | – | – | vcudxip all | – | – | v site | – | – |
| KPI library | v own | v direct | v team | v department | – | vcu assigned | – | – | vcudxip all | – | – | v site | – | – |
| Review cycles | v own | v direct | v team | v department | – | vcu assigned | – | – | vcudxip all | v assigned | v all | v site | – | – |
| Goals | vcu own | vcu direct | vcux team | vcux department | – | vcudxi assigned | – | – | vcudxip all | – | – | – | – | – |
| Appraisals | vc own | vup direct | vup team | vup department | – | vxup assigned | – | – | vxupa all | – | – | – | – | – |
| Feedback | v own | vcd direct | vcd team | vcd department | – | vcd assigned | – | – | vcd all | – | – | – | – | – |
| Improvement plans | v own | – | vcu team | vcu department | – | vcudxip assigned | – | – | vcudxip all | – | – | – | – | – |

## planning

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Manpower plan | – | – | – | v department | v all | vcuxi assigned | – | v assigned | vcudxip all | – | – | – | – | – |
| Manpower requisitions | – | – | vc own | vc department | v all | vcx assigned | – | – | vcx all | – | – | – | – | – |

## platform

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Users | – | – | – | – | – | – | – | – | v all | – | – | – | vcupi all | – |
| Roles | – | – | – | – | – | – | – | – | v all | – | – | – | vcud all | – |
| Roles of users | – | – | – | – | – | – | – | – | v all | – | – | – | vcudi all | – |
| Approval workflows | – | – | – | – | – | – | – | – | vcud all | – | – | – | vcud all | – |
| Approval steps | – | – | – | – | – | – | – | – | vcud all | – | – | – | vcud all | – |
| Automation rules | – | – | – | – | – | v assigned | – | – | vcud all | – | – | – | v all | – |
| Automation runs | – | – | – | – | – | – | – | – | v all | – | – | – | v all | – |
| Settings | – | – | – | – | – | – | – | – | vcu all | – | – | – | vcu all | – |
| Integrations | – | – | – | – | v all | – | – | – | v all | – | – | – | vcudp all | – |
| Integration logs | – | – | – | – | – | – | – | – | – | – | – | – | vp all | – |
| Help guides | v own | – | – | – | – | – | – | – | vcudi all | – | – | – | vcudi all | v own |
| Audit log | – | – | – | – | – | v assigned | – | v assigned | vx all | – | – | – | vx all | – |
| Data protection requests | vc own | – | – | – | – | – | – | – | vcp all | – | – | – | – | – |
| Retention rules | – | – | – | – | – | – | – | – | vcudp all | – | – | – | v all | – |

## probation

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Probation reviews | v own | vcu direct | vcu team | vcu department | – | vcux assigned | v assigned | – | vcux all | – | – | – | – | – |

## recruitment

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Job descriptions | – | – | v team | v department | vcuxip all | vcux assigned | – | – | vcudxip all | – | – | – | – | – |
| Jobs | v own | – | – | – | vcuxip all | vcux assigned | – | – | vcudxip all | – | – | – | – | – |
| Agencies | – | – | – | – | vcuxip all | vcux assigned | – | – | vcudxip all | – | – | – | – | – |
| Recruitment costs | – | – | – | – | vcuxip all | vcux assigned | – | v assigned | vcudxip all | – | – | – | – | – |
| Candidates | – | – | – | – | vcuxip all | vcu assigned | – | – | vcudxip all | – | – | – | – | v own |
| Applications | – | – | – | – | vcuxp all | vcxp assigned | – | – | vcuxp all | – | – | – | – | v own |
| Interviews | v own | – | – | – | vcuxp all | vcup assigned | – | – | vcup all | – | – | – | – | – |
| Scorecards | vcu own | – | – | – | v all | v assigned | – | – | v all | – | – | – | – | – |
| Technical assessments | – | – | – | – | vcux all | vc assigned | – | – | vcud all | – | – | – | – | – |
| Exams | – | – | – | – | vcudxi all | v all | – | – | vcudxi all | – | – | – | – | – |
| Exam questions | – | – | – | – | vcudxi all | v all | – | – | vcudxi all | – | – | – | – | – |
| Online exams | – | – | – | – | vxp all | vp assigned | – | – | vxp all | – | – | – | – | – |
| Paused candidates | – | – | – | – | vx all | v all | – | – | vxp all | – | – | – | – | – |

## relations

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Request categories | v own | – | – | – | – | v all | vcu all | – | vcud all | – | – | – | – | – |
| HR helpdesk | vc own | – | – | – | – | vcxp assigned | vcxp assigned | vp assigned | vcxp all | – | – | – | – | – |
| Messages | v own | – | – | – | – | v assigned | v assigned | v assigned | v all | – | – | – | – | – |
| Grievances and disciplinary cases | vc own | – | – | – | – | v own | – | – | vcuxp all | – | – | – | – | – |
| Case file | v own | – | – | – | – | v own | – | – | v all | – | – | – | – | – |
| Notices to me | v own | – | – | – | – | – | – | – | – | – | – | – | – | – |

## rewards

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Award categories | v own | – | – | – | – | v assigned | – | – | vcudxi all | – | – | – | – | – |
| Awards and nominations | v own | vc direct | vc team | vc department | – | vcxp assigned | – | – | vcxp all | – | – | vc site | – | – |

## selfservice

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Requests | v own | – | – | – | – | – | – | – | – | – | – | – | – | – |
| Delegations | vcud own | – | – | – | – | – | – | – | vcud all | – | – | – | v all | – |
| HR forms | v own | – | – | – | – | v assigned | vcu assigned | – | vcud all | – | – | – | – | – |
| Form answers | vc own | – | v team | – | – | vx assigned | vx assigned | – | vx all | – | – | – | – | – |
| Profile corrections | vc own | – | – | – | – | vc assigned | v assigned | – | vc all | – | – | – | – | – |

## settlement

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Final settlements | v own | – | – | – | – | vp assigned | – | vuxpa assigned | vuxpa all | – | – | – | – | – |

## shifts

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Shifts | v own | v direct | v team | v department | v all | vcu assigned | vcu assigned | v assigned | vcudxip all | – | – | v site | vcudxi all | – |
| Shift assignments | v own | v direct | v team | v department | – | vcudxip assigned | – | – | vcudxip all | – | – | vcu site | – | – |
| Rotation plans | v own | v direct | v team | v department | – | vcudxip assigned | – | – | vcudxip all | – | – | vcup site | – | – |
| Roster | v own | v direct | v team | v department | – | vcudxip assigned | v assigned | – | vcudxip all | – | – | vcud site | – | – |
| Shift changes and swaps | vc own | vc direct | vc team | v department | – | vcx assigned | – | v assigned | vcx all | – | – | vc site | – | – |
| Overtime | vc own | vc direct | vc team | v department | – | vcx assigned | – | v assigned | vcx all | – | – | vc site | – | – |

## skills

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Skills | v own | v direct | v team | v department | – | vcuxi assigned | – | – | vcudxi all | – | – | v site | – | – |
| Competency requirements | v own | v direct | v team | v department | – | vcuxi assigned | – | – | vcudxi all | – | – | v site | – | – |
| Employee skills | vcu own | vcup direct | vcup team | vcup department | – | vcudxip assigned | – | – | vcudxip all | – | – | – | – | – |
| Certifications | vcu own | v direct | vcux team | vcux department | – | vcudxi assigned | – | – | vcudxip all | – | – | – | – | – |

## statutory

| Records | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Statutory rules | – | – | – | – | – | v all | – | vcux all | vcux all | – | – | – | – | – |
| Minimum wages | – | – | – | – | – | v all | – | vcudxi all | vcudxi all | – | – | – | – | – |
| Tax declarations | vcu own | – | – | – | – | – | – | vx assigned | vx all | – | – | – | – | – |
| Investment proofs | vc own | – | – | – | – | – | – | vxp assigned | vxp all | – | – | – | – | – |
| Compliance calendar | – | – | – | – | – | v assigned | – | vcuxip assigned | vcuxip all | – | – | – | – | – |

## Functions and sensitive fields

A field marked as sensitive is hidden from anybody without its class, also in exports, reports, search and the assistant.

| Function or class | Employee | Team lead | Manager | Department head | Recruiter | HR executive | HR admin | Payroll and finance | HR head | Management | CEO and COO | Site supervisor | System admin | Candidate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Salary and payments | – | – | – | – | – | – | – | v assigned | v all | – | – | – | – | – |
| Bank details | – | – | – | – | – | v assigned | – | v assigned | v all | – | – | – | – | – |
| PAN, UAN and statutory numbers | – | – | – | – | – | v assigned | v assigned | v assigned | v all | – | – | – | – | – |
| Home address, personal phone and email, family | – | – | – | – | v all | v assigned | v assigned | – | v all | – | – | – | – | – |
| Health and disability | – | – | – | – | – | v assigned | v assigned | v assigned | v all | – | – | – | – | – |
| Candidate's present and expected pay | – | – | – | – | v all | v assigned | – | – | v all | – | – | – | – | – |
| Permission matrix | – | – | – | – | – | – | – | – | vu all | – | – | – | vu all | – |
| Workforce dashboard | – | – | – | v department | – | v assigned | v assigned | – | v all | v assigned | v all | – | – | – |
| Manpower dashboard | – | – | – | – | v all | v assigned | – | – | v all | v assigned | v all | – | – | – |
| Recruitment dashboard | – | – | – | – | v all | v assigned | – | – | v all | v assigned | v all | – | – | – |
| Onboarding dashboard | – | – | – | – | v all | v assigned | v assigned | – | v all | v assigned | v all | – | – | – |
| Attendance dashboard | – | – | v team | v department | – | v assigned | – | v assigned | v all | v assigned | v all | v site | – | – |
| Leave dashboard | – | – | v team | v department | – | v assigned | – | – | v all | v assigned | v all | v site | – | – |
| Payroll dashboard | – | – | – | – | – | – | – | v assigned | v all | v assigned | v all | – | – | – |
| Compliance dashboard | – | – | – | – | – | v assigned | – | v assigned | v all | v assigned | v all | – | – | – |
| Performance dashboard | – | – | – | v department | – | v assigned | – | – | v all | v assigned | v all | – | – | – |
| Training dashboard | – | – | – | – | – | v assigned | – | – | v all | v assigned | v all | – | – | – |
| Engagement dashboard | – | – | – | – | – | v assigned | v assigned | – | v all | v assigned | v all | – | – | – |
| Helpdesk dashboard | – | – | – | – | – | v assigned | v assigned | – | v all | v assigned | v all | – | – | – |
| Attrition dashboard | – | – | – | – | – | v assigned | – | – | v all | v assigned | v all | – | – | – |
| Exit and settlement dashboard | – | – | – | – | – | v assigned | – | v assigned | v all | v assigned | v all | – | – | – |
| HR cost dashboard | – | – | – | – | – | – | – | v assigned | v all | v assigned | v all | – | – | – |
| Executive dashboard | – | – | – | – | – | – | – | – | v all | v assigned | v all | – | – | – |
