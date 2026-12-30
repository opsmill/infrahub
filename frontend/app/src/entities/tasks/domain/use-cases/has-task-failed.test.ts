import { afterEach, describe, expect, test, vi } from "vitest";

import { checkTaskDetails } from "@/entities/tasks/domain/use-cases/check-task-details";
import { hasTaskFailed } from "@/entities/tasks/domain/use-cases/has-task-failed";

vi.mock("@/entities/tasks/domain/use-cases/check-task-details");

afterEach(() => {
  vi.resetAllMocks();
});

describe("hasTaskFailed", () => {
  test.each([
    { count: 1, expected: true },
    { count: 0, expected: false },
  ])("returns $expected when the server lists $count failed task", async ({ count, expected }) => {
    // GIVEN
    vi.mocked(checkTaskDetails).mockResolvedValue(count);

    // WHEN
    const result = await hasTaskFailed({ taskId: "task-1" });

    // THEN
    expect(result).toBe(expected);
    expect(checkTaskDetails).toHaveBeenCalledExactlyOnceWith(
      { ids: ["task-1"], state: ["FAILED", "CRASHED", "CANCELLED"] },
      { silenceErrors: true }
    );
  });
});
