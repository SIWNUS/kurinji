# What only the owner can supply

Everything here is built and tested against a stand-in. Nothing is shown as working until its real test passes.

| Item | Why it is needed | Where to enter it |
|---|---|---|
| GitHub sign-in | The code is committed locally. It could not be pushed because no valid GitHub sign-in was available. Create a **private** repository `hrms-platform`, then push `main`. | GitHub |
| Payroll professional | Every statutory rule must be checked against the official text. No official site could be reached when the values were entered, so all sources are secondary and “verified by” is empty. | Statutory rules |
| AI provider key | Assistant, summaries, drafting and matching. The rest of the product works without it. | AI settings |
| Mail server | Email notifications. Without it, messages appear only inside the product. | `.env` |
| Web push keys | Phone and desktop notifications. | `.env` |
| Public domain and HTTPS certificate | Careers site, Google for Jobs, installable app, push. | Deployment guide |
| Indeed partner account | Job Sync. | Connectors |
| LinkedIn partner approval | Job posting. | Connectors |
| Naukri or other partner APIs | Uses the configurable REST adapter. | Connectors |
| Accounting system access | Posting of salary journals. | Connectors |
| Single sign-on details | Optional company sign-in. | `.env` |
| Certified liveness check | The built-in face check is passive and has no certification. Its model file comes from an open-source project whose licence for the weights should be confirmed before commercial use. | Face adapter |
| Legal review | Letter templates, privacy notice, retention periods, and the face consent text. | Templates and settings |

## Could not be checked here

`docs.indeed.com` and `learn.microsoft.com` were blocked by the network this was built on. These details come from search results or memory and need a check before use: Indeed's token address and scope, its salary and expiry field names, some XML feed element names, and LinkedIn's operation for closing a job. Allow both hosts in the environment's network settings to have them checked.
