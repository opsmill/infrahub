import { describe, expect, test } from "vitest";

import { getCronFields, getCronFieldWidths } from "@/entities/tasks/domain/rules/get-cron-fields";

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

describe("getCronFieldWidths", () => {
  test("gives each field the length of its longest value", () => {
    expect(getCronFieldWidths(["20 2 * * *", "*/5 * * * *", "* * * * *"])).toEqual([3, 1, 1, 1, 1]);
  });

  test("leaves out an expression that does not have five fields", () => {
    expect(getCronFieldWidths(["@daily", "15 3 * * *"])).toEqual([2, 1, 1, 1, 1]);
  });
});
