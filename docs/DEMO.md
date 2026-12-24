# Show Kurinji to somebody

## Start

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) and about 6 GB of free disk space. In the folder of the project, on Windows, Mac or Linux:

```
docker compose --env-file demo.env up --build
```

The first time takes several minutes. When it is ready, open <http://localhost:8080> and press **Start the guided demo**. Nobody types a password.

The demo is Veldra Group: three invented companies, 300 invented people and a year of attendance, leave, pay and hiring. People keep arriving and leaving while it runs, and days when it was switched off are filled in. Some people work on a Sunday or a holiday, so there is always something to see.

## Before an important demo

1. Start fresh the evening before. This deletes everything done in the earlier demo, and nothing else:
   `docker compose --env-file demo.env down -v`, then the start command again.
2. Go through the story once on the computer and screen you will use.
3. Show it during Indian working hours if you can. Before 9 in the morning the offices are still empty.
4. For attendance by face, open “Shared phone” as the site supervisor and register your own face. The browser gives the camera only to `localhost` or to an address with https.

## The story, about ten minutes

The card at the bottom right shows the same words. “Next” changes the person and opens the screen.

<!-- story -->
|  | You are | Say | Do |
|---|---|---|---|
| 1 | Employee | **The day starts with one tap.** Every worker has the same first screen: am I in, how much leave do I have, when am I paid, what does my insurance cover. It works on any phone, and a punch made without a network is sent later. | Press “Punch in”. |
| 2 | Employee | **Leave without a form.** The balance is shown before asking. Holidays and weekly offs are not counted, and the request goes to the right person by itself. | Press “Apply for leave”, choose a day next week, and send it. |
| 3 | Manager | **The manager sees the same day.** This is the paper attendance register everybody knows, but live. Whoever is not in yet is easy to spot. | Point at the last column. The person who punched a minute ago is in it. |
| 4 | Manager | **A decision with the facts beside it.** Leave, claims, overtime and corrections wait in one list. Each request shows its balance and history, so nobody has to call HR. | Open the leave request you just sent and approve it. |
| 5 | Site supervisor | **Attendance at the gate.** Sites without computers use one shared phone or a camera at the gate, and attendance is taken by face. A photo held up to the camera is meant to be refused, and only workers who agreed are recognised. | Point at “Shared phone”. To show it live, open that page on a phone and register your own face. |
| 6 | Recruiter | **Hiring on one board.** Each column is a stage. The number on a card is the resume check: how well the resume fits the job, and whether the links in it are real. It advises. A person decides, and gives the reason. | Drag a card to the next column. |
| 7 | HR executive | **One record for each person.** Job, documents, pay, assets, training and every change with its date are in one place. Nothing is typed twice. | Open “Changes” to show who changed what, and when. |
| 8 | Payroll and finance | **Pay, step by step.** The run collects attendance, leave and loans by itself, compares with last month and lists what looks wrong. Whoever prepares a run cannot approve it. | Open “Changes since last run”. |
| 9 | Employee | **A payslip that explains itself.** Most questions to HR are about pay. Here each amount says how it was worked out. | Press “Basic pay”. |
| 10 | HR head | **The whole group on one page.** People at work today, positions to fill, and work that is late, across three companies. Each number opens the records behind it. | Press any number under “Work waiting”. |
| 11 | Department head | **One department, wherever it works.** The head of Production sees every production worker at every site, against the positions that were approved. People of other departments, and pay, are not here. | Point at “By site”. |
| 12 | CEO and COO | **Totals for the top, not people.** The CEO sees the companies side by side: people, attendance, people who left, cost. The management of one company gets the same for its own company only. This role cannot open anybody else's record, pay or leave: the server refuses, not only the screen. | Read one row of the table from left to right. |
| 13 | System admin | **Who can do what.** One table decides what each role sees, in screens, exports, search and the assistant. The administrator runs the system and still cannot see anybody's pay. | Choose “Manager” to see what managers can do. |
<!-- end -->

## Questions you may get

| Question | Answer |
|---|---|
| Is the pay correct for India? | The rules for PF, ESI, professional tax and income tax are built in and kept with dates. A payroll professional has to confirm every value before real use. Until then each run shows a warning, also in the demo. |
| Does it post to Naukri, LinkedIn or Indeed? | The connections are built, but each site needs a contract and keys. The careers site and its feeds work without them. |
| Does the AI decide who is hired or how anyone is rated? | No. It drafts and suggests, a person decides. It is switched off until you enter a key. |
| Can a photo fool the face check? | It is tested against simulated photos only. It has no certificate and has not been tried with a real gate camera. |
| Is it in use anywhere? | Say what is true on that day. The demo data is invented. |

## Keep in mind

- Anyone who can open the address can sign in as anyone, also as administrator. Use the demo on your own computer or a private network, not on the open internet, and never put real people in it.
- The demo keeps its data apart from an installation started without `demo.env`. Both use port 8080, so run one at a time.
