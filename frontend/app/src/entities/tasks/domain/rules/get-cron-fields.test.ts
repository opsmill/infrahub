import { describe, expect, test } from "vitest";

import { getCronFields, getCronFieldWidth } from "@/entities/tasks/domain/rules/get-cron-fields";

describe("getCronFields", () => {
  test("names the five fields of a cron expression", () => {
    expect(getCronFields("*/5 2 * * 1")).toEqual([
      { name: "minute", value: "*/5" },
      { name: "hour", value: "2" },
      { name: "day of month", value: "*" },
      { name: "month", value: "*" },
      { name: "day of week", value: "1" },
    ]);
  });

  test.each(["@daily", "0 0 * * * *", ""])("returns null for %j", (cron) => {
    expect(getCronFields(cron)).toBeNull();
  });
});

describe("getCronFieldWidth", () => {
  test("gives the length of the longest field value", () => {
    expect(getCronFieldWidth(["20 2 * * *", "*/5 * * * *", "* * * * *"])).toBe(3);
  });

  test("leaves out an expression that does not have five fields", () => {
    expect(getCronFieldWidth(["@daily", "15 3 * * *"])).toBe(2);
  });

  test("gives at least one character", () => {
    expect(getCronFieldWidth([])).toBe(1);
  });
});
