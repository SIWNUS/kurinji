import { afterEach, describe, expect, it, vi } from "vitest";
import { addDays, addMonths, clock, day, hours, initials, lakh, low, minuteOfDay, money, plural, sentence, taxYear, time, today } from "./format";

afterEach(() => vi.useRealTimers());

describe("money", () => {
  it("groups the Indian way", () => { expect(money("1234567.5", 2)).toBe("₹12,34,567.50"); expect(money(null)).toBe("–"); expect(money("0")).toBe("₹0"); });
  it("shortens large sums", () => { expect(lakh(25_000_000)).toBe("₹2.50 Cr"); expect(lakh(250_000)).toBe("₹2.50 L"); expect(lakh(900)).toBe("₹900"); });
});
describe("dates", () => {
  it("shows a date without moving it to another day", () => expect(day("2026-04-01")).toBe("1 Apr 2026"));
  it("shows times in India", () => { expect(time("2026-04-01T20:30:00Z").toLowerCase()).toBe("2:00 am"); expect(minuteOfDay("2026-04-01T20:30:00Z")).toBe(120); expect(minuteOfDay("2026-04-01T18:30:00Z")).toBe(0); });
  it("knows that India is already on the next day", () => { vi.useFakeTimers({ now: new Date("2026-03-31T19:00:00Z") }); expect(today()).toBe("2026-04-01"); expect(taxYear()).toBe("2026-27"); });
  it("changes the tax year on 1 April", () => { expect(taxYear("2027-03-31")).toBe("2026-27"); expect(taxYear("2027-04-01")).toBe("2027-28"); expect(taxYear("2099-12-01")).toBe("2099-00"); });
  it("steps over month and year ends", () => { expect(addDays("2026-12-31", 1)).toBe("2027-01-01"); expect(addDays("2028-02-28", 1)).toBe("2028-02-29"); expect(addMonths("2026-12-15", 2)).toBe("2027-02-01"); });
  it("shows shift times", () => { expect(clock("00:05:00")).toBe("12:05 am"); expect(clock("22:00")).toBe("10:00 pm"); expect(hours(483)).toBe("8 h 03 min"); });
});
describe("words", () => {
  it("keeps short forms in capitals", () => { expect(sentence("pf_number")).toBe("PF number"); expect(low("HR circular")).toBe("HR circular"); expect(low("Leave request")).toBe("leave request"); });
  it("counts", () => { expect(plural(1, "day")).toBe("1 day"); expect(plural(2, "person", "people")).toBe("2 people"); expect(initials("asha  devi kumar")).toBe("AD"); });
});
