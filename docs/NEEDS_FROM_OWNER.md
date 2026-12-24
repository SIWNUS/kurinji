# What only the owner can supply

Everything here is built and tested against a stand-in. Nothing is shown as working until its real test passes.

| Item | Why it is needed | Where to enter it |
|---|---|---|
| GitHub sign-in | The code is committed locally. It could not be pushed because no valid GitHub sign-in was available. Create a **private** repository `hrms-platform`, then push `main`. | GitHub |
| Payroll professional | Every statutory rule must be checked against the official text. The income tax slabs, rebate, surcharge and cess agree with the Income Tax Department portal and the 2026 Budget memorandum. All other values come from secondary sources, because the EPFO, ESIC and other official sites refuse automated reading or did not answer. “Verified by” is empty for every value. | Statutory rules |
| AI provider key | Assistant, summaries, drafting and matching. The rest of the product works without it. | AI settings |
| Mail server | Email notifications. Without it, messages appear only inside the product. | `.env` |
| Web push keys | Phone and desktop notifications. | `.env` |
| Public domain and HTTPS certificate | Careers site, Google for Jobs, installable app, push. | Deployment guide |
| Indeed partner account | Job Sync. | Connectors |
| LinkedIn partner approval | Job posting. LinkedIn states that it takes no new partners for this interface at present and points to Apply Connect. | Connectors |
| Naukri: paid subscription and a Zwayam Amplify key from the Naukri account manager | Posting to Naukri. Uses the configurable REST adapter, to be filled in from the documents that come with the key. | Connectors |
| Other boards' partner APIs | The same adapter. | Connectors |
| GitHub token without permissions | Optional. More repository checks an hour. | Connectors |
| Accounting system access | Posting of salary journals. | Connectors |
| Single sign-on details | Optional company sign-in. | `.env` |
| Certified liveness check | The built-in check (signs of a screen or paper, and a head turn on the shared phone) has no certification. If attendance fraud is a real risk, connect a service tested to ISO/IEC 30107-3. | `FACE_ADAPTER` in `workforce/faces.py` |
| Legal review | Letter templates, privacy notice, retention periods, and the face consent text. | Templates and settings |
| Your own letters | One scan, PDF or Word file of each letter you use, fed in under Letter templates. Until then the built-in texts are used. | Letter templates, “Read an existing letter” |
| Forms of your State | The three starting forms follow the central rules of 2026. A State can ask for its own format. | Forms |
| Exam questions | Three example exams come with the demo. Your technical teams must write or check the questions for each role. | Exams |
| Rules of each company | Look through the payment settings of each company once and mark each rule as checked. | Payment settings |

## Could not be checked here

- **Exam camera:** tested with a film of a face in the place of the camera, not with a real candidate.
- **Text reader for letters:** tested with clean scans made by a program. Old photocopies, stamps and handwriting come out worse.

- **Indeed:** its documentation site answers automated readers with a security check, so these details need a person: the token address and scope, the salary and expiry field names, and some XML feed element names.
- **Statutory sources:** see `STATUTORY_VALUES.md`, column Note.
- **Gate cameras:** tested with a real RTSP stream that played a film made from sample photos, not with a camera at a gate. Try one gate for two weeks beside the present method before relying on it. Measure how many people it misses, and check that it works equally well for everyone.
- **Real devices:** the shared phone was tested with a simulated camera and test photos, not on a phone at a site.
