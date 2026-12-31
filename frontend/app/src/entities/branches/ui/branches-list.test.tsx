import { QueryClient, useQueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, test, vi } from "vitest";

import { branchGitStatusQueryKeys } from "@/entities/branch-git-status/ui/queries/branch-git-status.query-keys";
import { mergeBranch } from "@/entities/branches/domain/use-cases/merge-branch";
import BranchesList from "@/entities/branches/ui/branches-list";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { useMergeBranch } from "@/entities/branches/ui/queries/merge-branch.mutation";
import { hasTaskFailed } from "@/entities/tasks/domain/use-cases/has-task-failed";
import { isTaskFinished } from "@/entities/tasks/domain/use-cases/is-task-finished";

import { render } from "../../../../tests/components/render";
import { deferred } from "../../../../tests/helpers/deferred";

vi.mock("@/entities/branches/ui/branches-table/branches-table", () => ({
  BranchesTable: () => <div>branches table</div>,
}));

vi.mock("@/entities/branches/ui/queries/get-branches-count.query", () => ({
  useGetBranchesCount: () => ({ data: 3, isPending: false, isRefetching: false, isError: false }),
}));

vi.mock("@/entities/nodes/filters/ui/hooks/use-filters", () => ({
  useFilters: () => [[], vi.fn()],
}));

vi.mock("@/entities/tasks/domain/use-cases/is-task-finished");
vi.mock("@/entities/tasks/domain/use-cases/has-task-failed");
vi.mock("@/entities/branches/domain/use-cases/merge-branch");

// The reload control is a clickable div with no role or accessible name.
const findReloadControl = (container: HTMLElement) =>
  container.querySelector<HTMLElement>(':has(> iconify-icon[icon="mdi:reload"])');

function CaptureQueryClient({ onClient }: { onClient: (client: QueryClient) => void }) {
  onClient(useQueryClient());
  return null;
}

afterEach(() => {
  window.history.replaceState(null, "");
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.resetAllMocks();
});

describe("BranchesList", () => {
  test("reloading refreshes both branches and repositories", async () => {
    // GIVEN
    const invalidateSpy = vi.spyOn(QueryClient.prototype, "invalidateQueries");
    const { container } = await render(<BranchesList />);
    const reloadControl = findReloadControl(container);
    expect(reloadControl).not.toBeNull();

    // WHEN
    reloadControl?.click();

    // THEN
    await expect
      .poll(() => invalidateSpy)
      .toHaveBeenCalledWith({ queryKey: branchesQueryKeys.all });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: branchGitStatusQueryKeys.all });
  });

  test("keeps the reload indicator busy until both refreshes finish", async () => {
    // GIVEN
    const pending: Array<() => void> = [];
    vi.spyOn(QueryClient.prototype, "invalidateQueries").mockImplementation(
      () => new Promise<void>((resolve) => pending.push(resolve))
    );
    const { container } = await render(<BranchesList />);
    expect(findReloadControl(container)?.className).not.toContain("animate-spin");

    // WHEN
    findReloadControl(container)?.click();

    // THEN
    await expect.poll(() => findReloadControl(container)?.className).toContain("animate-spin");
    await expect.poll(() => pending.length).toBe(2);
    pending[0]?.();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(findReloadControl(container)?.className).toContain("animate-spin");
    pending[1]?.();
    await expect.poll(() => findReloadControl(container)?.className).not.toContain("animate-spin");
  });

  test("does not spin the reload indicator for a background repository fetch", async () => {
    // GIVEN
    let client: QueryClient | undefined;
    const { container } = await render(
      <>
        <BranchesList />
        <CaptureQueryClient onClient={(c) => (client = c)} />
      </>
    );

    // WHEN
    client?.query({
      queryKey: [...branchGitStatusQueryKeys.all, "background"],
      queryFn: () => new Promise<never>(() => {}),
    });

    // THEN
    await expect.poll(() => client?.isFetching({ queryKey: branchGitStatusQueryKeys.all })).toBe(1);
    expect(findReloadControl(container)?.className).not.toContain("animate-spin");
  });

  test("refreshes the cached queries once at task end when the list opened before merge acceptance", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(hasTaskFailed).mockResolvedValue(false);
    vi.mocked(isTaskFinished).mockResolvedValueOnce(false).mockResolvedValue(true);
    const invalidateSpy = vi.spyOn(QueryClient.prototype, "invalidateQueries");
    const gitStatusInvalidations = () =>
      invalidateSpy.mock.calls.filter(
        ([filters]) => filters?.queryKey === branchGitStatusQueryKeys.all
      ).length;
    const fullRefreshes = () =>
      invalidateSpy.mock.calls.filter(
        ([filters]) => filters?.queryKey === undefined && filters?.refetchType !== "none"
      ).length;
    window.history.replaceState({ usr: { from: "/home" } }, "");
    const accepted = deferred<Awaited<ReturnType<typeof mergeBranch>>>();
    vi.mocked(mergeBranch).mockReturnValue(accepted.promise);
    function Details() {
      const { mutate } = useMergeBranch();
      return (
        <button type="button" onClick={() => mutate({ branchName: "work" })}>
          Merge
        </button>
      );
    }
    const page = await render(<Details />);
    await page.getByText("Merge").click();
    await expect.poll(() => mergeBranch).toHaveBeenCalledOnce();
    await page.rerender(<BranchesList />);
    accepted.resolve({ ok: true, taskId: "task-1" });
    await expect.poll(() => vi.mocked(isTaskFinished).mock.calls.length).toBe(1);
    expect(gitStatusInvalidations()).toBe(1);
    expect(isTaskFinished).toHaveBeenCalledWith({ taskId: "task-1" });
    expect(fullRefreshes()).toBe(0);

    // WHEN the next check finds the merge ended
    await vi.advanceTimersByTimeAsync(5000);

    // THEN every query is refreshed once, without writing a task into history
    await expect.poll(() => fullRefreshes()).toBe(1);
    expect(window.history.state.usr).toEqual({ from: "/home" });
    await vi.advanceTimersByTimeAsync(5000);
    expect(fullRefreshes()).toBe(1);
    expect(isTaskFinished).toHaveBeenCalledTimes(2);
    expect(hasTaskFailed).toHaveBeenCalledExactlyOnceWith({ taskId: "task-1" });
  });

  test("checks no task when opened without one", async () => {
    // WHEN
    await render(<BranchesList />);

    // THEN
    expect(isTaskFinished).not.toHaveBeenCalled();
  });
});
