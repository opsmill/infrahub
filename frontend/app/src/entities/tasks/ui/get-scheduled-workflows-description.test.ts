import { describe, expect, test } from "vitest";

import { getScheduledWorkflowsDescription } from "@/entities/tasks/ui/get-scheduled-workflows-description";

describe("getScheduledWorkflowsDescription", () => {
  test("names the length of the summary window", () => {
    // GIVEN
    const windowHours = 24;

    // WHEN
    const description = getScheduledWorkflowsDescription(windowHours);

    // THEN
    expect(description).toBe(
      "Background flows that Infrahub runs on a schedule, with their runs of the last 24 hours"
    );
  });

  test("leaves out the window when its length is unknown", () => {
    // GIVEN
    const windowHours = undefined;

    // WHEN
    const description = getScheduledWorkflowsDescription(windowHours);

    // THEN
    expect(description).toBe("Background flows that Infrahub runs on a schedule");
  });
});
