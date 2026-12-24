import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { approve, as, create, iso, press, read, said } from "./help";

test.setTimeout(170_000);
const APPROVERS = ["manager", "hr_exec", "hr_head", "payroll", "payroll2", "management"];
const PDF = Buffer.from("%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj 3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 300]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF");
/** The test server writes its mail to a log. A candidate opens the link in the newest one. */
async function mailedLink(to: string, part: string) {
  for (let i = 0; i < 40; i++) {
    const mails = readFileSync(process.env.E2E_MAIL!, "utf8").split("-".repeat(79)).filter((m) => m.includes(`To: ${to}`)).map((m) => m.includes("quoted-printable") ? m.replace(/=\r?\n/g, "").replace(/=3D/g, "=") : m);
    const link = mails.reverse().map((m) => m.match(/https?:\/\/\S+/g)?.find((u) => u.includes(part))).find(Boolean);
    if (link) return link;
    await new Promise((ok) => setTimeout(ok, 250));
  }
  throw new Error(`No mail with a link to ${part} for ${to}`);
}

test("from a requisition to a new employee", async ({ browser }) => {
  const stamp = Date.now().toString(36), title = `Quality engineer ${stamp}`, email = `asha.${stamp}@example.com`;
  const m = await as(browser, "manager"), own = (await read(m, "me/")).employee, me = await read(m, `r/employees/${own.id}/`);
  const req = await create(m, "/r/requisitions?new=1", "requisitions", { title, openings: "1", reason: "replacement", "@Replaces": own.code, justification: "The team is at its approved number, so this fills an existing place.", "@Company": me.company__label, "@Site": me.site__label, "@Department": me.department__label, "@Designation": "Site engineer" });
  const head = (await read(await as(browser, "hr_exec"), `r/departments/${me.department}/`)).head__label as string;
  await approve(browser, m, "requisitions", req, title, [head.match(/\((\w+)\)/)![1].toLowerCase(), ...APPROVERS]);

  const r = await as(browser, "recruiter");
  await r.goto(`/r/requisitions/${req}`);
  const job = (await read(r, `r/jobs/?requisition=${req}&q=${stamp}`)).results[0]?.id as number | undefined;
  expect(job, "the approval opens a job by itself").toBeTruthy();
  await r.goto(`/r/jobs/${job}`);
  await r.getByRole("button", { name: "Edit" }).click();
  await r.getByRole("dialog").locator("[name=body]").fill("Check the quality of concrete and steel at the site.");
  await r.getByRole("dialog").locator("[name=external]").check();
  await r.getByRole("dialog").getByRole("button", { name: "Save changes" }).click();
  await expect(r.getByRole("dialog")).toHaveCount(0);
  if ((await read(r, `r/jobs/${job}/`)).status !== "open") await press(r, "Open for applications");

  const outside = await (await browser.newContext()).newPage();
  await outside.goto(`/careers?q=${encodeURIComponent(title)}`);
  await outside.getByRole("link", { name: title }).click();
  await outside.getByLabel("Full name").fill("Asha Example");
  await outside.getByLabel("Email").fill(email);
  await outside.getByLabel("Phone").fill("9000000123");
  await outside.getByLabel("Years of experience").fill("4");
  await outside.locator("[name=resume]").setInputFiles({ name: "resume.pdf", mimeType: "application/pdf", buffer: PDF });
  await outside.locator("[name=consent]").check();
  await outside.waitForTimeout(3500); // the form refuses robots that answer at once
  await outside.getByRole("button", { name: "Send application" }).click();
  await expect(outside.locator("body")).toContainText("Your application is in");

  const app = (await read(r, `r/applications/?job=${job}`)).results[0].id;
  for (const stage of ["screening", "shortlisted", "interview"]) {
    await r.goto(`/r/applications/${app}`);
    await press(r, "Move to a stage", { stage });
  }
  const interview = await create(r, `/r/interviews?new=1`, "interviews", { "@Application": "Asha Example", round: "technical", starts_at: `${iso(1)}T11:00`, minutes: "45", mode: "video" }, async (d) => { await d.getByLabel(/^Panel/).fill(own.code); await d.locator("[role=listbox] [role=option]").first().click(); });
  await create(m, "/r/scorecards?new=1", "scorecards", { "@Interview": "Asha", recommendation: "yes", strengths: "Knows the test methods." }, async (d) => { for (const n of ["Knowledge", "Communication"]) await d.getByRole("group", { name: n }).getByRole("button", { name: "4" }).click(); });
  await r.goto(`/r/interviews/${interview}`);
  await press(r, "Mark as completed");
  await r.goto(`/r/applications/${app}`);
  await press(r, "Move to a stage", { stage: "selected" });
  const structure = (await read(r, "r/salary-structures/options/")).at(0)?.label;
  const offer = await create(r, "/r/offers?new=1", "offers", { "@Application": "Asha Example", "@Designation": "Site engineer", "@Grade": "Staff", "@Category": "Monthly staff", "@Manager": own.code, "@Structure": structure, annual_ctc: "540000", joining_on: iso(1), expires_on: iso(0) });
  await approve(browser, r, "offers", offer, "Asha", APPROVERS);
  await r.goto(`/r/offers/${offer}`);
  await press(r, "Send to candidate");

  await outside.goto(await mailedLink(email, "token="));
  await outside.getByRole("button", { name: "Open my application" }).click();
  await expect(outside.locator("#main h1")).toBeVisible();
  await outside.getByRole("link", { name: "Read and answer" }).click();
  await press(outside, "Accept this offer", { name: "Asha Example" });

  const h = await as(browser, "hr_exec");
  await h.goto(`/r/offers/${offer}`);
  await press(h, "Create the employee");
  const e = (await read(h, "r/employees/?q=Asha&sort=-code")).results.find((x: { first_name: string; last_name: string }) => x.first_name === "Asha" && x.last_name === "Example");
  expect(e.status).toBe("pre_joining");
  await h.goto(`/people/${e.id}`);
  await press(h, "Confirm joining");
  await expect(h.locator("#main").getByText("Active").first()).toBeVisible();
  expect((await read(h, `r/applications/${app}/`)).stage).toBe("hired");
  expect((await read(h, `r/checklist-items/?q=${e.code}`)).count + (await read(h, `r/checklists/?employee=${e.id}`)).count).toBeGreaterThan(0);
});

test("from a punch to a payslip", async ({ browser }) => {
  const e = await as(browser, "employee", true), own = (await read(e, "me/")).employee, me = await read(e, `r/employees/${own.id}/`);
  await e.getByRole("button", { name: /^Punch (in|out)$/ }).click();
  await expect(e.getByText(/In \d/).first()).toBeVisible();

  const p = await as(browser, "payroll");
  const runs = (await read(p, `r/payroll-runs/?company=${me.company}&pay_cycle=${me.pay_cycle}&page_size=100`)).results, open = runs.find((x: { status: string }) => ["draft", "simulated"].includes(x.status));
  let run = open?.id as number | undefined;
  if (!run) {
    const last = runs.map((x: { end: string }) => x.end).sort().at(-1) as string, next = (d: string, n: number) => new Date(Date.parse(`${d}T12:00:00Z`) + n * 86400_000).toISOString().slice(0, 10), start = next(last, 1);
    const end = next(`${next(start, 31).slice(0, 8)}${start.slice(8)}`, -1);
    run = await create(p, "/payroll?new=1", "payroll-runs", { "@Pay cycle": me.pay_cycle__label, "@Company": me.company__label, start, end, pay_date: end });
  }
  await p.goto(`/payroll/${run}`);
  await press(p, "Calculate");
  await press(p, "Verify");
  await expect(p.locator("#main").getByRole("button", { name: "Approve", exact: true })).toHaveCount(0); // whoever prepared it cannot approve it

  const a = await as(browser, "payroll2");
  await a.goto(`/payroll/${run}`);
  await press(a, "Approve");
  if ((await read(a, `r/payroll-runs/${run}/`)).status === "approved") await press(a, "Lock");
  await expect(a.getByRole("button", { name: "Calculate" })).toHaveCount(0);
  const openBank = async () => { await a.getByRole("button", { name: "Bank file" }).click(); await a.getByRole("dialog").locator("[type=submit]").click(); };
  const [file] = await Promise.all([a.waitForEvent("download"), openBank()]);
  expect(file.suggestedFilename()).toBeTruthy();
  if (!(await read(a, `payroll/${run}/`)).published_at) { await a.reload(); await press(a, "Publish payslips"); }

  await e.goto("/my-pay");
  await e.locator("[data-help=payslips] a").first().click();
  await expect(e.getByText(/Paid to you/)).toBeVisible();
  await e.getByRole("button", { name: "Basic pay" }).click();
  await expect(e.locator(".note").first()).toBeVisible();
  const [pdf] = await Promise.all([e.waitForEvent("download"), e.getByRole("button", { name: "PDF" }).or(e.getByRole("link", { name: "PDF" })).first().click()]);
  expect(pdf.suggestedFilename()).toContain(".pdf");
});

test("from a resignation to the final settlement", async ({ browser }) => {
  const hr = await as(browser, "hr_exec"), boss = await as(browser, "manager"), lead = (await read(boss, "me/")).employee;
  const team = (await read(hr, `r/employees/?manager=${lead.id}&status=active&page_size=50`)).results, exits = (await read(hr, "r/exits/?page_size=200")).results.map((x: { employee: number }) => x.employee);
  const who = team.reverse().find((t: { id: number; code: string }) => !exits.includes(t.id) && ![lead.id].includes(t.id));
  const e = await as(browser, who.code.toLowerCase(), true);
  const id = await create(e, "/r/exits?new=1", "exits", { kind: "resignation", reason: "relocation", requested_last_day: iso(0), details: "Moving to another town." });
  await approve(browser, hr, "exits", id, who.first_name, APPROVERS);
  await hr.goto(`/r/exits/${id}`);
  await press(hr, "Confirm the last day", { last_day: iso(0), waive: true });
  const h = await as(browser, "hr_head");
  for (let i = 0; i < 25; i++) {
    const list = (await read(h, `r/checklist-items/?status=open&checklist__employee=${who.id}&page_size=50`)).results;
    if (!list.length) break;
    await h.goto(`/r/checklist-items/${list[0].id}`);
    await press(h, "Mark as done");
  }
  await hr.goto(`/r/exits/${id}`);
  if (!(await read(hr, `r/exits/${id}/`)).completed_on) await press(hr, "End employment now");
  expect((await read(hr, `r/employees/${who.id}/`)).status).toBe("separated");

  const p = await as(browser, "payroll");
  let s = (await read(p, `r/settlements/?employee=${who.id}`)).results[0]?.id;
  if (!s) s = await create(p, "/r/settlements?new=1", "settlements", { "@Exit": who.code });
  await p.goto(`/r/settlements/${s}`);
  await press(p, "Calculate");
  await expect(p.getByText("Payable").first()).toBeVisible();
  await press(p, "Verify");
  await expect(p.locator("#main").getByRole("button", { name: "Approve", exact: true })).toHaveCount(0);
  const a = await as(browser, "payroll2");
  await a.goto(`/r/settlements/${s}`);
  await press(a, "Approve");
  await press(a, "Record payment", { paid_on: iso(0), reference: "UTR0001" });
  await said(a, /.+/);
  const paid = await read(a, `r/settlements/${s}/`);
  expect(paid.status).toBe("paid");
  expect(Number(paid.net)).toBeCloseTo(Number(paid.payable) - Number(paid.recoverable), 2);
});
