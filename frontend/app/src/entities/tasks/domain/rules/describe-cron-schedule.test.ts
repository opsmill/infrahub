import { describe, expect, test } from "vitest";

import { describeCronSchedule } from "@/entities/tasks/domain/rules/describe-cron-schedule";

describe("describeCronSchedule", () => {
  test.each([
    ["* * * * *", "Every minute"],
    ["*/1 * * * *", "Every minute"],
    ["*/5 * * * *", "Every 5 minutes"],
    ["*/30 * * * *", "Every 30 minutes"],
    ["17 * * * *", "Every hour at minute 17"],
    ["7 2 * * *", "Every day at 02:07 UTC"],
    ["45 13 * * *", "Every day at 13:45 UTC"],
  ])("describes %s", (cron, description) => {
    expect(describeCronSchedule(cron)).toBe(description);
  });

  test.each([
    ["0 0 * * 1", "a day of the week"],
    ["0 0 1 * *", "a day of the month"],
    ["0 */2 * * *", "an hour step"],
    ["*/0 * * * *", "a step of zero"],
    ["*/40 * * * *", "a step that does not divide the hour"],
    ["60 2 * * *", "a minute out of range"],
    ["0 24 * * *", "an hour out of range"],
    ["@daily", "a shortcut"],
    ["0 0 * * * *", "six fields"],
  ])("leaves out %s, which has %s", (cron) => {
    expect(describeCronSchedule(cron)).toBeNull();
  });
});
