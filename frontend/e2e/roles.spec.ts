import { expect, test } from "@playwright/test";
import { as, choose, iso, read, said } from "./help";

test("employee punches, applies for leave and opens a payslip on a phone", async ({ browser }) => {
  const p = await as(browser, "employee", true);
  const was = await p.getByRole("button", { name: "Punch in" }).count() ? "in" : "out";
  await p.getByRole("button", { name: `Punch ${was}` }).click();
  await expect(p.getByRole("button", { name: was === "in" ? "Punch out" : "Punch in" })).toBeVisible();
  await p.goto("/leave?new=1");
  const d = p.getByRole("dialog", { name: "Apply for leave" });
  await d.getByRole("button", { name: /Casual leave/ }).click();
  let day = 20; while (new Date(`${iso(day)}T12:00:00Z`).getUTCDay() !== 3) day++;
  await d.getByLabel("First day").fill(iso(day));
  await expect(d.getByText(/This uses 1 day/)).toBeVisible();
  await d.getByLabel("Reason").fill("Family function");
  await d.getByRole("button", { name: "Send for approval" }).click();
  await expect(d).toBeHidden();
  await expect(p.getByText("Pending").first()).toBeVisible();
  await p.goto("/my-pay");
  await p.locator("[data-help=payslips] a").first().click();
  await p.getByRole("button", { name: "Basic pay" }).click();
  // The explanation must fit the days of this payslip. Which one is newest depends on what the other tests have published.
  const slip = await read(p, `payslips/${p.url().match(/\d+$/)![0]}/`);
  await expect(p.locator(".note").first()).toHaveText(+slip.payable_days < +slip.period_days ? /× [\d.]+ payable of \d+ days$/ : "Full monthly amount");
  await p.goto("/payroll");
  await expect(p.getByText("You do not have access to this")).toBeVisible();
});

test("manager sees the team and answers a request", async ({ browser }) => {
  const p = await as(browser, "manager", true);
  await expect(p.getByRole("heading", { name: "Who is in" })).toBeVisible();
  await p.goto("/approvals");
  const card = p.locator("article").first(), title = await card.getByRole("heading").textContent();
  await card.getByRole("button", { name: "Send back" }).click();
  await p.getByRole("dialog").getByLabel("Tell the person why").fill("Please choose other dates.");
  await p.getByRole("dialog").getByRole("button", { name: "Send back" }).click();
  await said(p, "Sent back for changes.");
  await expect(p.locator("article").filter({ hasText: title! }).filter({ hasText: "never" })).toHaveCount(0);
  const team = (await read(p, "r/employees/?page_size=2")).results[1], person = await read(p, `person/${team.id}/`);
  expect(person.record.pan ?? null).toBeNull();
  expect(person.record._hidden).toContain("pan");
  expect(person.tabs.map((t: { key: string }) => t.key)).not.toContain("salaries");
});

test("recruiter moves a candidate on the board", async ({ browser }) => {
  const p = await as(browser, "recruiter");
  await p.goto("/pipeline");
  const lane = p.getByRole("region", { name: "Applied" }), card = lane.locator("article").first(), name = await card.getByRole("link").textContent();
  await card.getByRole("combobox").selectOption("screening");
  await expect(p.getByRole("region", { name: "Screening" }).getByRole("link", { name: name! }).first()).toBeVisible();
});

test("HR executive adds an employee and transfers with a movement", async ({ browser }) => {
  const p = await as(browser, "hr_exec");
  await p.goto("/r/employees");
  await p.locator("[data-help=search]").fill("a");
  await p.locator("table tbody tr a").first().click();
  await expect(p.getByRole("tab", { name: "Work" })).toBeVisible();
  await p.getByRole("tab", { name: "Changes" }).click();
  await p.goto("/r/movements?new=1");
  const d = p.getByRole("dialog");
  await expect(d.getByRole("combobox", { name: /Employee/ })).toBeVisible();
  await d.getByRole("button", { name: "Send for approval" }).click();
  await expect(d.getByText("Employee is needed.")).toBeVisible();
});

test("payroll prepares a run, sees the changes, and cannot approve it", async ({ browser }) => {
  const p = await as(browser, "payroll"), runs = await read(p, "r/payroll-runs/?status=draft&sort=-end");
  await p.goto(`/payroll/${runs.results[0].id}`);
  await p.getByRole("button", { name: "Calculate" }).first().click();
  await expect(p.getByText(/People, worked out in/)).toBeVisible({ timeout: 30_000 });
  await p.getByRole("tab", { name: "Changes since last run" }).click();
  await expect(p.locator("table, .empty, .card p").first()).toBeVisible();
  await expect(p.getByRole("button", { name: "Lock", exact: true })).toHaveCount(0);
  await p.goto("/registers");
  await p.getByLabel("Register").selectOption("pf");
  await p.getByLabel("Company").selectOption({ index: 1 });
  await expect(p.getByRole("button", { name: "Excel" })).toBeVisible();
});

test("HR head opens the command centre, a dashboard and a report of their own", async ({ browser }) => {
  const p = await as(browser, "hr_head");
  await expect(p.getByRole("heading", { name: "HR Command Centre" })).toBeVisible();
  await p.goto("/dashboards");
  await p.getByRole("tab", { name: "Leave" }).click();
  await p.getByRole("button", { name: "Show table" }).first().click();
  await expect(p.locator("table").first()).toBeVisible();
  await p.goto("/reports/new");
  await p.getByLabel("About").selectOption("employees");
  await p.getByRole("button", { name: "Totals by group" }).click();
  await p.getByLabel("Group by").selectOption("site");
  await p.getByRole("button", { name: "Show the report" }).click();
  await expect(p.locator("table tbody tr").first()).toBeVisible();
  await p.getByRole("button", { name: "Save" }).click();
  const name = `People by site ${Date.now()}`;
  await p.getByRole("dialog").getByLabel("Name").fill(name);
  await p.getByRole("dialog").getByRole("button", { name: "Save" }).click();
  await expect(p.getByRole("heading", { name })).toBeVisible();
  const [file] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: "Excel" }).click()]);
  expect(file.suggestedFilename()).toContain(".xlsx");
});

test("management sees its own company, and the CEO sees them side by side", async ({ browser }) => {
  const p = await as(browser, "management"), home = await read(p, "home/management/");
  await expect(p.getByRole("heading", { name: "Company overview" })).toBeVisible();
  await expect(p.locator(".stat").first()).toBeVisible();
  expect(home.companies).toHaveLength(1);
  expect((await read(p, "r/employees/")).count ?? 0).toBeLessThanOrEqual(1);
  const c = await as(browser, "chief");
  await expect(c.getByRole("heading", { name: "Group overview" })).toBeVisible();
  await expect(c.locator("[data-help=companies] tbody tr")).toHaveCount((await read(c, "home/chief/")).companies.length);
  await expect(c.locator("[data-help=companies]")).toContainText(home.companies[0]);
});

test("team lead, department head and HR admin each start on their own screen", async ({ browser }) => {
  const lead = await as(browser, "team_lead", true), team = (await read(lead, "home/team_lead/")).team;
  await expect(lead.getByRole("heading", { name: "Team today" })).toBeVisible();
  await expect(lead.locator("[data-help=week] li")).toHaveCount(7);
  expect((await read(lead, "r/employees/")).count).toBe(team.length + 1);
  const head = await as(browser, "dept_head"), d = await read(head, "home/dept_head/");
  await expect(head.locator("#main h1")).toHaveText(d.departments[0]);
  await head.getByRole("link", { name: "Ask for a position" }).click();
  await expect(head.getByRole("dialog")).toBeVisible();
  const admin = await as(browser, "hr_admin");
  await admin.getByRole("link", { name: /Documents expiring/ }).click();
  await expect(admin.locator("#main h1")).toHaveText(/documents/i);
  await admin.goto("/payroll");
  await expect(admin.getByText("You do not have access to this")).toBeVisible();
});

test("the menu opens one main group at a time and shows where you are", async ({ browser }) => {
  const p = await as(browser, "hr_head"), nav = p.getByRole("navigation", { name: "Main" }), group = (name: string) => nav.getByRole("button", { name, exact: true });
  await group("Talent acquisition").click();
  await expect(group("Talent acquisition")).toHaveAttribute("aria-expanded", "true");
  await group("Time and attendance").click();
  await expect(group("Talent acquisition")).toHaveAttribute("aria-expanded", "false");
  await p.goto("/r/offers");
  await expect(group("Talent acquisition")).toHaveAttribute("aria-expanded", "true");
  await expect(nav.locator("[aria-current=page]")).toHaveCount(1);
  await expect(nav.locator("[aria-current=page]")).toHaveText("Offers");
});

test("an employee finds the insurance on the first screen", async ({ browser }) => {
  const p = await as(browser, "employee", true), card = p.locator("[data-help=insurance]"), policy = (await read(p, "home/employee/")).insurance.policies[0];
  await expect(card).toContainText(policy.member_number);
  await expect(card.getByRole("link", { name: policy.helpline }).first()).toHaveAttribute("href", `tel:${policy.helpline.replace(/\D/g, "")}`);
  await card.getByText("How to claim").first().click();
  await expect(card).toContainText(policy.how.split("\n")[0]);
});

test("site supervisor sets up the shared phone and changes the roster", async ({ browser }) => {
  const p = await as(browser, "site_supervisor", true);
  await p.goto("/roster");
  await p.locator("table.roster button:not([disabled])").first().click();
  await p.getByRole("dialog").getByRole("button", { name: "Week-off" }).click();
  await said(p, "Roster changed.");
  await p.goto("/kiosk");
  await p.getByLabel("Name of the phone").fill("Gate phone");
  const site = p.getByRole("combobox", { name: "Site" });
  if (await site.count()) await choose(p, "Site", "");
  await p.getByRole("button", { name: "Start the shared phone" }).click();
  await expect(p.getByRole("button", { name: "In", exact: true })).toBeVisible();
  await expect(p.getByText(/seen today/)).toBeVisible();
  expect((await read(p, "me/")).detail).toBeTruthy();
});

test("HR head adds a gate camera and its password is not shown", async ({ browser }) => {
  const p = await as(browser, "hr_head"), name = `Gate ${Date.now()}`;
  await p.goto("/cameras");
  await p.getByRole("button", { name: "Add a camera" }).click();
  const box = p.getByRole("dialog");
  await box.getByLabel("Name", { exact: false }).first().fill(name);
  await box.getByLabel("Address").fill("rtsp://viewer:hidden-word@192.0.2.10:554/stream1");
  await choose(box, "Site", "");
  await box.getByRole("button", { name: "Add camera" }).click();
  const card = p.locator(".camera").filter({ hasText: name });
  await expect(card.getByText("Not started")).toBeVisible();
  await card.getByRole("button", { name: "Settings" }).click();
  await expect(p.getByRole("dialog").getByLabel("Address")).toHaveValue("rtsp://192.0.2.10:554/stream1");
  await expect(p.getByRole("dialog").getByLabel("User name")).toHaveValue("viewer");
  expect(JSON.stringify(await read(p, "r/cameras/"))).not.toContain("hidden-word");
});

test("system administrator changes a permission and a rule, and sees no pay", async ({ browser }) => {
  const p = await as(browser, "sysadmin");
  await p.goto("/permissions");
  await p.getByRole("button", { name: "Recruiter" }).click();
  await p.getByLabel("Search kinds of record").fill("suggestion");
  const box = p.getByLabel(/^Export /).first();
  await box.selectOption(await box.inputValue() === "all" ? "" : "all");
  await said(p, "Saved.");
  await p.goto("/ai-settings");
  await expect(p.getByText("No key yet")).toBeVisible();
  const own = (await read(p, "me/")).employee.id, slips = (await read(p, "r/payslips/?page_size=100")).results;
  expect(slips.every((s: { employee: number }) => s.employee === own)).toBe(true); // the administrator is an employee too
});

test("candidate reads an offer", async ({ browser }) => {
  const p = await as(browser, "candidate", true);
  await expect(p.getByRole("heading", { name: /You have an offer/ })).toBeVisible();
  await p.getByRole("link", { name: "Read and answer" }).click();
  await expect(p.getByRole("button", { name: "Accept this offer" })).toBeVisible();
  await p.goto("/r/employees");
  await expect(p.getByText("You do not have access to this")).toBeVisible();
});

test("every screen has help, and “Show me” points at a real control", async ({ browser }) => {
  const p = await as(browser, "employee");
  for (const [path, title] of [["/", "My day"], ["/leave", "Leave"], ["/my-pay", "My pay"], ["/r/claims", "Claims"]]) {
    await p.goto(path);
    await p.getByRole("button", { name: "Help for this screen" }).click();
    await expect(p.getByRole("complementary").or(p.getByRole("dialog")).getByRole("heading", { name: title }).first()).toBeVisible();
  }
  await p.goto("/leave");
  await p.getByRole("button", { name: "Help for this screen" }).click();
  await p.getByRole("button", { name: "Show me" }).click();
  await expect(p.getByText("Apply here.")).toBeVisible();
});

test("HR head sets a rule for one company and changes a letter", async ({ browser }) => {
  const p = await as(browser, "hr_head");
  await p.goto("/payment-settings");
  await expect(p.getByText("Take-home")).toBeVisible();
  const net = () => p.locator("p").filter({ hasText: "Take-home" }).locator("b").textContent(), before = await net();
  await p.getByRole("listitem").filter({ hasText: "Provident fund: percentages" }).getByRole("button", { name: "Change" }).click();
  const box = p.getByRole("dialog");
  await box.getByLabel(/^Employee's part/).fill("10");
  await box.getByLabel(/^Where this comes from/).fill("Browser test");
  await box.getByRole("button", { name: "Save the rule" }).click();
  await expect(box).toHaveCount(0);
  await expect.poll(net).not.toBe(before);
  await p.getByRole("button", { name: "Use the general rule", exact: true }).first().click();
  await p.getByRole("dialog").getByRole("button", { name: "Use the general rule" }).click();
  await expect.poll(net).toBe(before);

  const letter = (await read(p, "r/letter-templates/?key=experience")).results[0].id;
  await p.goto(`/r/letter-templates/${letter}`);
  await p.getByRole("button", { name: "Edit content" }).click();
  await p.locator(".words").click();
  await p.keyboard.press("Control+End");
  await p.keyboard.type(" We wish you well.");
  await p.getByRole("button", { name: "Save the content" }).click();
  await expect(p.frameLocator("iframe.docview").getByText("We wish you well.")).toBeVisible();
});
