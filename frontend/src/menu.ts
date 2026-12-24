import type { MenuItem, MenuSection } from "./app";

/** Which menu entries belong to an address, the closest first. */
export function entriesFor(menu: MenuSection[], path: string, search: string) {
  const here = path + search, found: { section: string; group: string; item: MenuItem; fit: number }[] = [];
  for (const s of menu) for (const g of s.groups) for (const item of g.items) {
    const [base, query] = item.url.split("?"), at = path === base || (base !== "/" && path.startsWith(`${base}/`));
    if (at) found.push({ section: s.section, group: g.name, item, fit: base.length * 10 + (query ? here.startsWith(item.url) ? 5 : -5 : 0) });
  }
  return found.sort((a, b) => b.fit - a.fit).filter((f, _, all) => f.fit === all[0].fit);
}
