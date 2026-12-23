import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flush, punch, waiting } from "./offline";

const answer = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

it("keeps a punch when there is no connection, and sends the same one later", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
  expect(await punch({ direction: "in" }, 1)).toBeNull();
  const kept = waiting();
  expect(kept).toHaveLength(1);
  const send = vi.fn().mockImplementation(async () => answer(201, { detail: "ok" }));
  vi.stubGlobal("fetch", send);
  await flush();
  expect(waiting()).toHaveLength(0);
  expect(JSON.parse(send.mock.calls[0][1].body)).toEqual(kept[0].body); // same id and time, so the server records it once
});
it("does not keep a punch that the server refused", async () => {
  vi.stubGlobal("fetch", vi.fn().mockImplementation(async () => answer(400, { detail: "You are outside the site." })));
  await expect(punch({ direction: "in" }, 1)).rejects.toThrow("outside the site");
  expect(waiting()).toHaveLength(0);
});
it("keeps the punch while the server is down", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
  await punch({ direction: "out" }, 1);
  vi.stubGlobal("fetch", vi.fn().mockImplementation(async () => answer(503, {})));
  await flush();
  expect(waiting()).toHaveLength(1);
});
