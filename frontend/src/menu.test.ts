import { expect, it } from "vitest";
import type { MenuSection } from "./app";
import { entriesFor } from "./menu";

const item = (label: string, url: string) => ({ label, url, icon: "doc" });
const menu: MenuSection[] = [
  { section: "Overview", icon: "home", groups: [{ name: "Today", items: [item("Home", "/")] }] },
  { section: "Talent acquisition", icon: "briefcase", groups: [{ name: "Joining", items: [item("Before the first day", "/r/checklists?kind=pre_joining"), item("Checklists", "/r/checklists")] }] },
  { section: "People", icon: "users", groups: [{ name: "Records", items: [item("Employees", "/r/employees")] }] },
];
const labels = (path: string, search = "") => entriesFor(menu, path, search).map((f) => f.item.label);

it("finds the menu entry of an address", () => {
  expect(labels("/")).toEqual(["Home"]);
  expect(labels("/r/employees/12")).toEqual(["Employees"]);
  expect(labels("/r/nothing")).toEqual([]);
});
it("prefers the entry with the same filter", () => {
  expect(labels("/r/checklists", "?kind=pre_joining")).toEqual(["Before the first day"]);
  expect(labels("/r/checklists")).toEqual(["Checklists"]);
});
