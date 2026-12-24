import { type Browser, expect, type Locator, type Page } from "@playwright/test";

const PASSWORD = process.env.DEMO_PASSWORD ?? "demo-pass-2026";
/** Signs in on the real screen and returns the page. `who` is a role of the demo accounts, or a worker code. */
export async function as(browser: Browser, who: string, phone = false): Promise<Page> {
  const context = await browser.newContext(phone ? { viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true } : {}), page = await context.newPage();
  page.on("pageerror", (e) => { throw e; });
  await page.goto("/");
  await page.locator("[name=username]").fill(/^[a-z]+\d{5}$/.test(who) ? who : `demo.${who}`);
  await page.locator("[name=password]").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("#main h1")).toBeVisible();
  return page;
}
export const said = (page: Page, text: string | RegExp) => expect(page.locator(".toasts").getByText(text).first()).toBeVisible();
export async function choose(scope: Page | Locator, label: string | RegExp, text: string) {
  const box = scope.getByRole("combobox", { name: label });
  await box.fill(text);
  await scope.locator("[role=listbox] [role=option]").filter({ hasText: text }).first().click();
}
/** Reads through the same API the screens use, with the session of this page. */
export const read = (page: Page, path: string) => page.evaluate(async (p) => (await fetch(`/api/${p}`)).json(), path);
/** Lets each person in turn approve what waits for them, on the approvals screen, until the record is approved. */
export async function approve(browser: Browser, watcher: Page, resource: string, id: number, title: string | RegExp, people: string[]) {
  for (const who of people) {
    if ((await read(watcher, `r/${resource}/${id}/`)).status === "approved") return;
    const page = await as(browser, who);
    await page.goto("/approvals");
    await expect(page.locator("#main h1")).toHaveText("Approvals");
    await expect(page.locator(".load")).toHaveCount(0);
    const card = page.locator("article").filter({ has: page.locator(`a[href="/r/${resource}/${id}"]`) }).filter({ hasText: title });
    for (let i = 0; i < 3 && await card.count(); i++) {
      if (!await card.getByRole("button", { name: "Approve", exact: true }).click({ timeout: 4000 }).then(() => true, () => false)) break; // the card has just gone
      const dialog = page.getByRole("dialog");
      await page.waitForTimeout(300);
      if (await dialog.count()) await dialog.getByRole("button", { name: "Approve" }).click();
      await said(page, "Approved.");
      await page.waitForTimeout(400);
    }
    await page.context().close();
  }
  expect((await read(watcher, `r/${resource}/${id}/`)).status).toBe("approved");
}
export const iso = (days = 0) => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + days * 86400_000));
/** Presses a button of a record, fills its questions if it has any, and waits for the server's answer. Returns that answer. */
export async function press(page: Page, name: string, values: Record<string, string | boolean> = {}) {
  await page.locator("#main").getByRole("button", { name, exact: true }).first().click();
  const dialog = page.getByRole("dialog", { name: new RegExp(`^${name}`) }), done = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/do/"));
  await page.waitForTimeout(150);
  if (await dialog.count()) { await fill(dialog, values); await dialog.getByRole("button", { name, exact: true }).click(); }
  const answer = await done;
  expect(answer.ok(), `${name}: ${await answer.text()}`).toBeTruthy();
  await expect(dialog).toHaveCount(0);
  return answer.json();
}
/** Fills a form. Plain keys are field names; keys that start with @ are labels of fields that search for a record. */
export async function fill(scope: Locator, values: Record<string, string | boolean>) {
  for (const [key, value] of Object.entries(values)) {
    if (key.startsWith("@")) { await choose(scope, new RegExp(`^${key.slice(1)}`), String(value)); continue; }
    const el = scope.locator(`[name="${key}"]`), tag = await el.evaluate((e) => (e as HTMLInputElement).type);
    if (tag === "checkbox") await el.setChecked(!!value);
    else if (tag.startsWith("select")) await el.selectOption(String(value));
    else await el.fill(String(value));
  }
}
/** Adds a record on its own screen and returns its number. */
export async function create(page: Page, address: string, resource: string, values: Record<string, string | boolean>, before?: (d: Locator) => Promise<void>) {
  await page.goto(address);
  const dialog = page.getByRole("dialog").last();
  await expect(dialog.locator("[type=submit]")).toBeVisible();
  await fill(dialog, values);
  await before?.(dialog);
  const done = page.waitForResponse((r) => r.request().method() === "POST" && r.url().endsWith(`/api/r/${resource}/`));
  await dialog.locator("[type=submit]").click();
  const answer = await done;
  expect(answer.ok(), await answer.text()).toBeTruthy();
  return (await answer.json()).id as number;
}
