import { expect, test } from "@playwright/test";

const url = process.env.DEMO_URL!;

test("the guided demo opens every screen as the right person", async ({ page }) => {
  page.on("pageerror", (e) => { throw e; });
  await page.goto(url);
  await expect(page.locator("[name=password]")).toHaveCount(0);
  await page.getByRole("button", { name: "Start the guided demo" }).click();
  const card = page.getByRole("complementary", { name: "Guided demo" });
  await expect(card).toContainText("1 of"); // the page has changed over by now
  const { steps, people } = await page.evaluate(async () => (await fetch("/api/auth/demo/")).json());
  expect(steps.length).toBeGreaterThan(10);
  for (const [i, s] of steps.entries()) {
    await expect(card).toContainText(`${i + 1} of ${steps.length}`);
    await expect(card.getByRole("heading")).toHaveText(s.title);
    await expect(page.getByRole("combobox", { name: "Demo person" })).toHaveValue(s.who);
    await expect(page.locator("#main h1")).toBeVisible();
    await expect(page.locator("#main")).not.toContainText(/There is no such page|You do not have access|Try again/);
    if (s.control) await expect(page.locator("#main [data-demo]")).toBeVisible();
    await card.getByRole("button", { name: i + 1 < steps.length ? "Next" : "Finish" }).click();
  }
  await expect(card).toHaveCount(0);
  const boss = people.find((x: { who: string }) => x.who === "hr_head");
  await page.getByRole("combobox", { name: "Demo person" }).selectOption("hr_head");
  await expect(page.locator("#main h1")).toHaveText("HR Command Centre");
  await expect(page.getByRole("combobox", { name: "Demo person" })).toContainText(boss.name);
});

test("a visitor picks a person on a phone, and can still use a password", async ({ browser }) => {
  const p = await (await browser.newContext({ viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true })).newPage();
  await p.goto(url);
  await p.getByRole("button", { name: "Sign in with a password" }).click();
  await expect(p.locator("[name=password]")).toBeVisible();
  await p.goto(url);
  await p.getByRole("button", { name: /^Manager/ }).click();
  await expect(p.locator("#main h1")).toHaveText("My team");
  expect(await p.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
});

test("the recruiter sees who has real projects and turns somebody down", async ({ page }) => {
  page.on("pageerror", (e) => { throw e; });
  await page.goto(url);
  await page.getByRole("button", { name: /^Recruiter/ }).click();
  await expect(page.locator("#main h1")).toBeVisible();
  await page.goto(`${url}/pipeline?advice=turn_down&sort=score`);
  await expect(page.locator(".deal")).toHaveCount(2);
  await page.getByRole("link", { name: "Ritika Bansal" }).click();
  await expect(page.locator("#main")).toContainText("was looked at 3 times");
  await expect(page.locator("#main")).toContainText("Built the stock app with Python and Django.");
  await page.getByRole("button", { name: "Turn down" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Turn down" }).click();
  await expect(page.getByText("Turned down. The candidate gets an email.")).toBeVisible();
  await page.goto(`${url}/pipeline?advice=turn_down`);
  await expect(page.getByRole("region", { name: "Rejected" })).toContainText("Ritika Bansal");
  await page.goto(`${url}/r/jobs`);
  await page.getByRole("link", { name: "Web developer" }).first().click();
  await expect(page.locator("#main")).toContainText("Where it is listed");
});
