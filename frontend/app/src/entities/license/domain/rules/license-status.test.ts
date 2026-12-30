import { describe, expect, test } from "vitest";

import { nextCalendarDay } from "./license-status";

describe("nextCalendarDay", () => {
  test.each([
    ["America/Santiago", "2027-04-04T03:30:00Z", "2027-04-04T04:00:00Z"],
    ["America/Santiago", "2027-09-04T15:30:00Z", "2027-09-05T04:00:00Z"],
    ["America/Nuuk", "2027-10-30T01:30:00Z", "2027-10-31T02:00:00Z"],
    ["America/Nuuk", "2027-03-27T01:30:00Z", "2027-03-27T02:00:00Z"],
  ])("finds the next date in %s from %s", (timezone, iso, boundary) => {
    expect(nextCalendarDay({ now: new Date(iso), timezone })).toBe(Date.parse(boundary));
  });

  test("uses the browser calendar for an unsupported zone", () => {
    expect(nextCalendarDay({ now: new Date(2027, 0, 1, 23), timezone: "Unknown/Zone" })).toBe(
      new Date(2027, 0, 2).getTime()
    );
  });
});
