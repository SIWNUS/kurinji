# Integration guide

Set up connectors under **Integrations** as system administrator. Each has settings, a test, a log and repeat attempts (after 10, 20, 40 minutes and so on). A connector says **Connected** only after its test has passed. Secrets are stored encrypted and never shown again.

## Job boards

| Connector | Account | State |
|---|---|---|
| Google for Jobs | none | Works once the site is public. Job pages carry `JobPosting` data; the sitemap is `/careers/sitemap.xml` |
| XML feed | none, but each board must accept the feed | `/careers/jobs.xml`. Some element names could not be compared with Indeed's page, which refuses automated reading. Let the board validate the feed |
| Indeed Job Sync | Indeed partner | Written from the published interface; the token address, scope and salary and expiry fields still need a check with Indeed |
| LinkedIn | LinkedIn partner | Follows LinkedIn's version 202611 (`simpleJobPostings:batchCreate`), read on 23 December 2026. **LinkedIn says it takes no new partners for this interface** and points to Apply Connect |
| Naukri | paid subscription and a Zwayam Amplify key from the Naukri account manager | Generic REST connector, not tried with a real key |
| Others | the board's API access | Generic REST connector |

**How a job goes out and people come in.** “Open for applications” sends the job to every connected board at once, and “Close” takes it back. Each board gets its own link to the job page (`?from=<number>`), so a person who applies there arrives here with the name of the board. Boards that send applications themselves use the webhook below. The job's own page shows the state and the number of applications for each board.

**GitHub (optional).** Repositories in resumes are checked without an account, up to 60 questions an hour. A personal access token without any permission raises that to 5,000. Never give the token access to private repositories.

The product never reads job boards by scraping and never signs in to one like a person.

**Generic REST connector:** address for a new job, address for closing one, address for the test, name of the header with the key, and a JSON template. `{id} {title} {description} {company} {city} {state} {postcode} {url} {date} {employment_type} {salary_min} {salary_max}` are filled in.

## Webhooks

**Out.** Signed JSON for `job.open`, `job.close`, `employee.joined`, `exit.approved`, `lastday.reached`, `movement.approved`, `asset.request`:

```json
{"event": "employee.joined", "data": {"code": "VIN0042"}}
```

**In.** `POST /api/webhooks/<number>/`, the address on the connector. Purpose `punches`:

```json
{"punches": [{"code": "VIN0042", "at": "2026-04-01T08:58:00+05:30", "id": "991", "device": "gate-1", "direction": "in"}]}
```

`direction` may be left out. A repeated `id` from the same device is ignored, so a device may send again safely. At most 5,000 at a time. The answer lists accepted, repeated and wrong rows. Purpose `applications`: `{"job": "site-engineer", "name": "", "email": "", "phone": "", "location": "", "cover_note": "", "consent": true}`.

An application may also carry `"experience_years": 5`, `"links": ["https://…"]` and `"resume": {"name": "cv.pdf", "data": "<base64>"}` (PDF or Word). The name of the connector is shown as the place the person came from, so make one connector for each board.

**Signature**, both directions: headers `X-Timestamp` (seconds) and `X-Signature` = HMAC-SHA256 in hexadecimal over `timestamp + "." + body` with the shared secret. Messages older than five minutes are refused.

```python
import hashlib, hmac, time
stamp = str(int(time.time()))
sign = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
```

## Accounting

Locking a run makes a journal, which can be downloaded as Excel in any case.

- **REST:** `{"company", "date", "lines": [{"account", "cost_centre", "debit", "credit"}]}` to your address.
- **Tally:** posts a voucher to Tally's XML server. Ledger names must match. Tally is usually on the office network, so the server needs `INTEGRATIONS_ALLOW_PRIVATE=1`.

## Banks

Bank files come from **Payments** after a run is locked. Check the format once with your bank.

## Company sign-in, mail, notifications

See the [deployment guide](DEPLOYMENT.md).

## AI

The administrator adds a key under **AI settings**: Anthropic, OpenAI, Google Gemini or any OpenAI-compatible address. Press **Test**, then choose a model for each feature and a monthly limit. Personal keys work only if the administrator allows them. Addresses inside your network are refused unless `AI_ALLOW_PRIVATE_ENDPOINTS=1`.

Before text is sent, ID numbers, bank details, phone numbers, email and postal addresses are removed. Names and amounts can remain, so agree on data handling with the provider. Sending images to a provider is off until the administrator turns it on.

## Faces

The built-in matcher runs on your server; nothing goes to a third party. `FACE_ADAPTER` selects the adapter in `workforce/faces.py`.

The liveness check has two parts, and neither is certified:

- **Signs of a screen or paper.** Two small models by Minivision (Apache License 2.0, see `backend/models_onnx`) score each picture. A camera uses the average of the last twelve seconds, because one picture proves little.
- **A head turn, on the shared phone.** The phone asks for a small turn to the left or right, chosen at random. The nose must move between the eyes, and the turned picture must not be explainable as the first one printed on something flat. The pictures of the turn are compared and never stored. The setting `face-turn` switches it off.

A video of the right person turning the right way, played on a good screen, can still get through, and so can a mask. Cameras cannot ask for a turn, so they are the weaker of the two.

Gate cameras use the same matcher. `manage.py watch_cameras` opens each RTSP stream over TCP, and `workforce/cameras.py` turns the pictures into punches. See the administrator guide for setting them up.

## API

`/api/docs/` when signed in. Requests use the sign-in cookie and, for changes, the `X-CSRFToken` header. For machine-to-machine data use webhooks.
