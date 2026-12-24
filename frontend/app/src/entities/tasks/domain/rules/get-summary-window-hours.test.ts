import { describe, expect, test } from "vitest";

import type { ScheduledWorkflow } from "@/entities/tasks/domain/model/scheduled-workflow";
import { getSummaryWindowHours } from "@/entities/tasks/domain/rules/get-summary-window-hours";

import { generateScheduledWorkflow } from "../../../../../tests/fake/scheduled-workflow";

const generateWorkflow = (windowStart: string, windowEnd: string) =>
  generateScheduledWorkflow({ windowStart, windowEnd });

describe("getSummaryWindowHours", () => {
  test("returns the length of the window in hours", () => {
    // GIVEN
    const workflows = [
      generateWorkflow("2026-11-30T12:00:00+00:00", "2026-12-01T12:00:00+00:00"),
      generateWorkflow("2026-11-30T12:00:00+00:00", "2026-12-01T12:00:00+00:00"),
    ];

    // WHEN
    const hours = getSummaryWindowHours(workflows);

    // THEN
    expect(hours).toBe(24);
  });

  test("rounds a window that is not a whole number of hours to the nearest hour", () => {
    // GIVEN
    const workflows = [generateWorkflow("2026-12-01T10:15:00+00:00", "2026-12-01T12:00:00+00:00")];

    // WHEN
    const hours = getSummaryWindowHours(workflows);

    // THEN
    expect(hours).toBe(2);
  });

  test("returns undefined for an empty list", () => {
    // GIVEN
    const workflows: ScheduledWorkflow[] = [];

    // WHEN
    const hours = getSummaryWindowHours(workflows);

    // THEN
    expect(hours).toBeUndefined();
  });
});
