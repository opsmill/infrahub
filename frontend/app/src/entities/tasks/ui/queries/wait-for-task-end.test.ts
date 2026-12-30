import { QueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, test, vi } from "vitest";

import { clearSessionCache } from "@/entities/authentication/ui/queries/clear-session-cache";
import { isTaskFinished } from "@/entities/tasks/domain/use-cases/is-task-finished";
import { isTaskFinishedQueryOptions } from "@/entities/tasks/ui/queries/is-task-finished.query";
import { waitForTaskEnd } from "@/entities/tasks/ui/queries/wait-for-task-end";

vi.mock("@/entities/tasks/domain/use-cases/is-task-finished");

afterEach(() => {
  vi.useRealTimers();
  vi.resetAllMocks();
});

describe("waitForTaskEnd", () => {
  test("resolves once the task is finished", async () => {
    // GIVEN
    vi.mocked(isTaskFinished).mockResolvedValue(true);

    // WHEN
    const waiting = waitForTaskEnd(new QueryClient(), "task-1");

    // THEN
    await expect(waiting).resolves.toBe("ended");
    expect(isTaskFinished).toHaveBeenCalledExactlyOnceWith({ taskId: "task-1" });
  });

  test("recognizes an already completed task without starting a second poll", async () => {
    const client = new QueryClient();
    const taskId = "completed";
    client.setQueryData(isTaskFinishedQueryOptions({ taskId }).queryKey, true);

    await expect(waitForTaskEnd(client, taskId)).resolves.toBe("ended");
    expect(isTaskFinished).not.toHaveBeenCalled();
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
    await expect(waiting).resolves.toBe("unknown");
  });

  test("stops checking the task when the session cache is cleared", async () => {
    // GIVEN
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    vi.mocked(isTaskFinished).mockResolvedValue(false);
    const queryClient = new QueryClient();
    const waiting = waitForTaskEnd(queryClient, "task-1");
    await expect.poll(() => queryClient.isFetching()).toBe(0);

    // WHEN
    clearSessionCache(queryClient);

    // THEN
    await expect(waiting).resolves.toBe("interrupted");
    await vi.advanceTimersByTimeAsync(60_000);
    expect(isTaskFinished).toHaveBeenCalledTimes(1);
  });
});
