import { QueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, test, vi } from "vitest";

import { isTaskFinished } from "@/entities/tasks/domain/use-cases/is-task-finished";
import { isTaskFinishedQueryOptions } from "@/entities/tasks/ui/queries/is-task-finished.query";
import { waitForTaskEnd } from "@/entities/tasks/ui/queries/wait-for-task-end";

vi.mock("@/entities/tasks/domain/use-cases/is-task-finished");

afterEach(() => {
  vi.resetAllMocks();
});

describe("waitForTaskEnd", () => {
  test("resolves once the task is finished", async () => {
    // GIVEN
    vi.mocked(isTaskFinished).mockResolvedValue(true);

    // WHEN
    const waiting = waitForTaskEnd(new QueryClient(), "task-1");

    // THEN
    await expect(waiting).resolves.toBeUndefined();
    expect(isTaskFinished).toHaveBeenCalledExactlyOnceWith({ taskId: "task-1" });
  });

  test("keeps waiting while the task runs", async () => {
    // GIVEN
    vi.mocked(isTaskFinished).mockResolvedValue(false);
    const onEnd = vi.fn();

    // WHEN
    const queryClient = new QueryClient();
    waitForTaskEnd(queryClient, "task-1").then(onEnd);

    // THEN
    await expect.poll(() => vi.mocked(isTaskFinished).mock.calls.length).toBe(1);
    await expect.poll(() => queryClient.isFetching()).toBe(0);
    expect(onEnd).not.toHaveBeenCalled();
    queryClient.clear();
  });

  test("stops waiting when the last allowed check fails", async () => {
    // GIVEN
    vi.mocked(isTaskFinished).mockRejectedValue(new Error("Server unreachable"));
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { queryKey } = isTaskFinishedQueryOptions({ taskId: "task-1" });
    for (let check = 0; check < 359; check += 1) queryClient.setQueryData(queryKey, false);

    // WHEN
    const waiting = waitForTaskEnd(queryClient, "task-1");

    // THEN
    await expect(waiting).resolves.toBeUndefined();
  });
});
