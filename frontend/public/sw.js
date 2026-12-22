/* Keeps the app itself on the device, so it opens without a connection. Personal data is never stored here. */
const CACHE = "app-1";
self.addEventListener("install", (e) => e.waitUntil((async () => {
  const c = await caches.open(CACHE), page = await fetch("/", { cache: "no-store" });
  if (!page.ok) throw new Error("The app could not be stored");
  const files = [...(await page.clone().text()).matchAll(/(?:src|href)="(\/[^"]+)"/g)].map((m) => m[1]);
  await c.put("/", page);
  await Promise.all(files.map((f) => c.add(f).catch(() => undefined)));
  await self.skipWaiting();
})()));
self.addEventListener("activate", (e) => e.waitUntil((async () => { for (const k of await caches.keys()) if (k !== CACHE) await caches.delete(k); await self.clients.claim(); })()));
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin || /^\/(api|careers|static|media)(\/|$)/.test(u.pathname)) return;
  if (e.request.mode === "navigate") {
    e.respondWith(fetch(e.request).then(async (r) => { if (r.ok) await (await caches.open(CACHE)).put("/", r.clone()); return r; }).catch(async () => (await caches.match("/")) ?? Response.error()));
  } else if (u.pathname.startsWith("/assets/")) {
    e.respondWith(caches.match(e.request).then((hit) => hit ?? fetch(e.request).then(async (r) => { if (r.ok) await (await caches.open(CACHE)).put(e.request, r.clone()); return r; })));
  }
});
self.addEventListener("push", (e) => { let d = {}; try { d = e.data.json(); } catch { /* an empty message */ } e.waitUntil(self.registration.showNotification(d.title ?? "Kurinji", { icon: "/icon-192.png", badge: "/icon-192.png", data: { url: d.url ?? "/" } })); });
self.addEventListener("notificationclick", (e) => { e.notification.close(); const to = new URL(e.notification.data?.url ?? "/", location.origin); e.waitUntil((async () => { const url = to.origin === location.origin ? to.href : location.origin; for (const c of await self.clients.matchAll({ type: "window" })) { if ("navigate" in c) { await c.focus(); return c.navigate(url); } } return self.clients.openWindow(url); })()); });
