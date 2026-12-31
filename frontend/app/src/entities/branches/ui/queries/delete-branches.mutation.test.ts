import { QueryClientProvider } from "@tanstack/react-query";
import { Provider } from "jotai";
import React from "react";
import { toast } from "react-toastify";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import { clearSessionCache } from "@/entities/authentication/ui/queries/clear-session-cache";
import { branchGitStatusQueryKeys } from "@/entities/branch-git-status/ui/queries/branch-git-status.query-keys";
import {
  BRANCHES_PER_PAGE,
  getBranchesFromApi,
} from "@/entities/branches/api/get-branches-from-api";
import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { deleteBranches } from "@/entities/branches/domain/use-cases/delete-branches";
import { branchesState } from "@/entities/branches/stores";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { useDeleteBranchesMutation } from "@/entities/branches/ui/queries/delete-branches.mutation";
import {
  useGetBranches,
  useGetBranchesPaginated,
} from "@/entities/branches/ui/queries/get-branches.query";
import {
  deletingBranchIdsState,
  listedBranchesState,
} from "@/entities/branches/ui/stores/listed-branches.atom";
import { hasTaskFailed } from "@/entities/tasks/domain/use-cases/has-task-failed";
import { isTaskFinished } from "@/entities/tasks/domain/use-cases/is-task-finished";
import { isTaskFinishedQueryOptions } from "@/entities/tasks/ui/queries/is-task-finished.query";
import { showTaskStartedToast } from "@/entities/tasks/ui/toast-task-started";

import { generateBranch } from "../../../../../tests/fake/branch";
import { deferred } from "../../../../../tests/helpers/deferred";

const { onBranchesDeleted } = vi.hoisted(() => ({ onBranchesDeleted: vi.fn() }));

vi.mock("react-toastify", { spy: true });
vi.mock("@/entities/branches/api/get-branches-from-api");
vi.mock("@/entities/branches/domain/use-cases/delete-branches");
vi.mock("@/entities/branches/ui/hooks/use-navigate-after-branch-removal", () => ({
  useNavigateAfterBranchRemoval: () => ({ onBranchesDeleted }),
}));
vi.mock("@/entities/tasks/domain/use-cases/has-task-failed");
vi.mock("@/entities/tasks/domain/use-cases/is-task-finished");
vi.mock("@/entities/tasks/ui/toast-task-started");

const wrapper = ({ children }: { children: React.ReactNode }) =>
  React.createElement(
    Provider,
    { store },
    React.createElement(QueryClientProvider, { client: queryClient }, children)
  );

const names = (branches: BranchListItem[] | undefined) => branches?.map(({ name }) => name);
const listedBranch = (name: string, id = `id-of-${name}`) => generateBranch({ id, name });
const toBranchEdge = ({ id, name, status }: BranchListItem) => ({
  node: { id, name: { value: name }, status: { value: status } },
});
const branchesResponse = (branches: BranchListItem[]) =>
  ({
    data: { InfrahubBranch: { edges: branches.map(toBranchEdge) } },
  }) as unknown as Awaited<ReturnType<typeof getBranchesFromApi>>;

const initialBranches = store.get(branchesState);
const listedNames = () => store.get(listedBranchesState).map(({ name }) => name);
const toastedMessages = () =>
  vi
    .mocked(toast)
    .mock.calls.map(([alert]) => (alert as React.ReactElement<{ message: string }>).props.message);

describe("useDeleteBranchesMutation", () => {
  beforeEach(() => {
    store.set(branchesState, [listedBranch("feature-1"), listedBranch("feature-2")]);
    vi.mocked(isTaskFinished).mockResolvedValue(true);
    vi.mocked(hasTaskFailed).mockResolvedValue(false);
  });

  afterEach(() => {
    vi.useRealTimers();
    store.set(deletingBranchIdsState, []);
    vi.resetAllMocks();
    vi.restoreAllMocks();
    queryClient.clear();
    store.set(branchesState, initialBranches);
  });

  test.each([
    { outcome: "completes", hasFailed: false },
    { outcome: "fails", hasFailed: true },
  ])(
    "reloads branches and branch Git status when the deletion task $outcome",
    async ({ hasFailed }) => {
      // GIVEN
      let endTask = () => {};
      vi.mocked(isTaskFinished).mockImplementation(
        () => new Promise((resolve) => (endTask = () => resolve(true)))
      );
      vi.mocked(hasTaskFailed).mockResolvedValue(hasFailed);
      vi.mocked(deleteBranches).mockResolvedValue({
        accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "task-1" }],
        refused: [],
      });
      const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });
      await result.current.mutateAsync({
        branches: [listedBranch("feature-1")],
        deleteFromGit: false,
      });
      const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");

      // WHEN
      endTask();

      // THEN
      await expect
        .poll(() => invalidateSpy)
        .toHaveBeenCalledWith({ queryKey: branchGitStatusQueryKeys.all });
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: branchesQueryKeys.all, exact: true });
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: branchesQueryKeys.lists() });
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: branchesQueryKeys.counts() });
    }
  );

  test("reloads the branches at once, and leaves out the branch the server still lists", async () => {
    // GIVEN
    const serverBranches = [listedBranch("feature-1"), listedBranch("feature-2")];
    vi.mocked(getBranchesFromApi).mockResolvedValue(branchesResponse(serverBranches));
    vi.mocked(isTaskFinished).mockResolvedValue(false);
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "task-1" }],
      refused: [],
    });
    const { result } = await renderHook(
      () => ({
        deletion: useDeleteBranchesMutation(),
        all: useGetBranches(),
        paginated: useGetBranchesPaginated(),
      }),
      { wrapper }
    );
    await expect.poll(() => names(result.current.all.data)).toEqual(["feature-1", "feature-2"]);
    await expect.poll(() => queryClient.isFetching()).toBe(0);
    vi.mocked(getBranchesFromApi).mockClear();

    // WHEN
    await result.current.deletion.mutateAsync({ branches: [listedBranch("feature-1")] });

    // THEN
    await expect.poll(() => vi.mocked(getBranchesFromApi).mock.calls.length).toBe(2);
    await expect.poll(() => queryClient.isFetching()).toBe(0);
    expect(listedNames()).toEqual(["feature-2"]);
    await expect.poll(() => names(result.current.all.data)).toEqual(["feature-2"]);
    await expect
      .poll(() => names(result.current.paginated.data?.pages.flat()))
      .toEqual(["feature-2"]);
  });

  test("leaves out a branch created after the full branch list was loaded", async () => {
    // GIVEN
    store.set(branchesState, [listedBranch("feature-2")]);
    vi.mocked(getBranchesFromApi).mockResolvedValue(
      branchesResponse([listedBranch("feature-1"), listedBranch("feature-2")])
    );
    vi.mocked(isTaskFinished).mockResolvedValue(false);
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "task-1" }],
      refused: [],
    });
    const { result } = await renderHook(
      () => ({ deletion: useDeleteBranchesMutation(), paginated: useGetBranchesPaginated() }),
      { wrapper }
    );
    await expect
      .poll(() => names(result.current.paginated.data?.pages.flat()))
      .toEqual(["feature-1", "feature-2"]);

    // WHEN
    await result.current.deletion.mutateAsync({ branches: [listedBranch("feature-1")] });

    // THEN
    await expect
      .poll(() => names(result.current.paginated.data?.pages.flat()))
      .toEqual(["feature-2"]);
  });

  test("still offers the next page after a branch of a full page is deleted", async () => {
    // GIVEN
    const fullPage = Array.from({ length: BRANCHES_PER_PAGE }, (_, index) =>
      listedBranch(`feature-${index}`)
    );
    vi.mocked(getBranchesFromApi).mockResolvedValue(branchesResponse(fullPage));
    vi.mocked(isTaskFinished).mockResolvedValue(false);
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "task-1" }],
      refused: [],
    });
    const { result } = await renderHook(
      () => ({ deletion: useDeleteBranchesMutation(), paginated: useGetBranchesPaginated() }),
      { wrapper }
    );
    await expect.poll(() => result.current.paginated.hasNextPage).toBe(true);

    // WHEN
    await result.current.deletion.mutateAsync({ branches: [listedBranch("feature-1")] });

    // THEN
    await expect
      .poll(() => result.current.paginated.data?.pages.flat().length)
      .toBe(BRANCHES_PER_PAGE - 1);
    expect(result.current.paginated.hasNextPage).toBe(true);
  });

  test("lists the branch again when its deletion failed and the server still lists it", async () => {
    // GIVEN
    vi.mocked(getBranchesFromApi).mockResolvedValue(branchesResponse([listedBranch("feature-1")]));
    let endTask = () => {};
    vi.mocked(isTaskFinished).mockImplementation(
      () => new Promise((resolve) => (endTask = () => resolve(true)))
    );
    vi.mocked(hasTaskFailed).mockResolvedValue(true);
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "task-1" }],
      refused: [],
    });
    const { result } = await renderHook(
      () => ({ deletion: useDeleteBranchesMutation(), all: useGetBranches() }),
      { wrapper }
    );
    await expect.poll(() => names(result.current.all.data)).toEqual(["feature-1"]);
    await result.current.deletion.mutateAsync({ branches: [listedBranch("feature-1")] });
    await expect.poll(() => names(result.current.all.data)).toEqual([]);

    // WHEN
    endTask();

    // THEN
    await expect.poll(() => names(result.current.all.data)).toEqual(["feature-1"]);
  });

  test.each([
    { cause: "its status cannot be read", hasEnded: true },
    { cause: "the checks of the task run out", hasEnded: false },
  ])("says that the result is not known when $cause", async ({ hasEnded }) => {
    // GIVEN
    if (hasEnded) {
      vi.mocked(hasTaskFailed).mockRejectedValue(new Error("Server unreachable"));
    } else {
      vi.mocked(isTaskFinished).mockResolvedValue(false);
      const { queryKey } = isTaskFinishedQueryOptions({ taskId: "task-1" });
      for (let check = 0; check < 359; check += 1) queryClient.setQueryData(queryKey, false);
      await queryClient.invalidateQueries({ queryKey });
    }
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "task-1" }],
      refused: [],
    });
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({ branches: [listedBranch("feature-1")] });

    // THEN
    await expect
      .poll(toastedMessages)
      .toEqual([
        "Infrahub could not check whether branch feature-1 was deleted. Open the task list for details.",
      ]);
  });

  test("ignores a deletion accepted after the session cache was cleared", async () => {
    const response = deferred<Awaited<ReturnType<typeof deleteBranches>>>();
    vi.mocked(deleteBranches).mockReturnValue(response.promise);
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });
    const pending = result.current.mutateAsync({ branches: [listedBranch("feature-1")] });
    await expect.poll(() => deleteBranches).toHaveBeenCalledOnce();
    clearSessionCache(queryClient);
    response.resolve({
      accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "previous-task" }],
      refused: [],
    });
    await pending;
    expect(onBranchesDeleted).not.toHaveBeenCalled();
    expect(showTaskStartedToast).not.toHaveBeenCalled();
    expect(isTaskFinished).not.toHaveBeenCalled();
    expect(listedNames()).toEqual(["feature-1", "feature-2"]);
  });

  test("shows no result to the next user when the session ends during the deletion", async () => {
    // GIVEN
    vi.mocked(isTaskFinished).mockResolvedValue(false);
    vi.mocked(hasTaskFailed).mockResolvedValue(true);
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "task-1" }],
      refused: [],
    });
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });
    await result.current.mutateAsync({ branches: [listedBranch("feature-1")] });
    await expect.poll(() => vi.mocked(isTaskFinished).mock.calls.length).toBe(1);
    await expect.poll(() => queryClient.isFetching()).toBe(0);

    // WHEN
    clearSessionCache(queryClient);

    // THEN
    await expect.poll(listedNames).toEqual(["feature-1", "feature-2"]);
    expect(hasTaskFailed).not.toHaveBeenCalled();
    expect(toastedMessages()).toEqual([]);
  });

  test.each([
    { answer: "the server says that the task failed", settle: () => Promise.resolve(true) },
    {
      answer: "the request for the task result fails",
      settle: () => Promise.reject(new Error("Server unreachable")),
    },
  ])(
    "shows no result to the next user when the session ends before $answer",
    async ({ settle }) => {
      // GIVEN
      let answer = () => {};
      vi.mocked(hasTaskFailed).mockImplementation(
        () => new Promise((resolve) => (answer = () => resolve(settle())))
      );
      vi.mocked(deleteBranches).mockResolvedValue({
        accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "task-1" }],
        refused: [],
      });
      const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });
      await result.current.mutateAsync({ branches: [listedBranch("feature-1")] });
      await expect.poll(() => vi.mocked(hasTaskFailed).mock.calls.length).toBe(1);
      clearSessionCache(queryClient);

      // WHEN
      answer();

      // THEN
      await expect.poll(listedNames).toEqual(["feature-1", "feature-2"]);
      expect(toastedMessages()).toEqual([]);
    }
  );

  test("leaves only the accepted branches, before removing them from the branch list", async () => {
    // GIVEN
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "task-1" }],
      refused: [{ name: "feature-2", reason: "Deletion refused" }],
    });
    const listedWhenLeaving: string[][] = [];
    onBranchesDeleted.mockImplementation(async () => {
      await Promise.resolve();
      listedWhenLeaving.push(listedNames());
    });
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({
      branches: [listedBranch("feature-1"), listedBranch("feature-2")],
    });

    // THEN
    expect(onBranchesDeleted).toHaveBeenCalledExactlyOnceWith(["feature-1"], expect.any(Function));
    expect(listedWhenLeaving).toEqual([["feature-1", "feature-2"]]);
    expect(listedNames()).toEqual(["feature-2"]);
    expect(toastedMessages()).toEqual(["Failed to delete branch: feature-2. Deletion refused"]);
  });

  test("lists a branch whose deletion failed again while another deletion runs", async () => {
    // GIVEN
    vi.mocked(getBranchesFromApi).mockResolvedValue(
      branchesResponse([listedBranch("feature-1"), listedBranch("feature-2")])
    );
    vi.mocked(isTaskFinished).mockImplementation(async ({ taskId }) => taskId === "task-1");
    vi.mocked(hasTaskFailed).mockResolvedValue(true);
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [
        { id: "id-of-feature-1", name: "feature-1", taskId: "task-1" },
        { id: "id-of-feature-2", name: "feature-2", taskId: "task-2" },
      ],
      refused: [],
    });
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({
      branches: [listedBranch("feature-1"), listedBranch("feature-2")],
    });

    // THEN
    await expect.poll(listedNames).toEqual(["feature-1"]);
    expect(showTaskStartedToast).not.toHaveBeenCalled();
    expect(toastedMessages()).toEqual([
      "Deletion of 2 branches started. Open the task list to view the tasks.",
      "Failed to delete branch: feature-1. The deletion started but did not finish. Open the task list for details.",
    ]);
  });

  test("lists a new branch that has the name of a deleted one", async () => {
    // GIVEN
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "task-1" }],
      refused: [],
    });
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });
    await result.current.mutateAsync({ branches: [listedBranch("feature-1")] });
    await expect.poll(listedNames).toEqual(["feature-2"]);

    // WHEN
    store.set(branchesState, [listedBranch("feature-1", "id-of-the-new-branch")]);

    // THEN
    expect(listedNames()).toEqual(["feature-1"]);
  });

  test("reloads a loaded page until the server stops listing the deleted branch", async () => {
    // GIVEN
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const feature1 = listedBranch("feature-1");
    vi.mocked(getBranchesFromApi).mockResolvedValue(branchesResponse([feature1]));
    vi.mocked(isTaskFinished).mockResolvedValue(false);
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "task-1" }],
      refused: [],
    });
    const { result } = await renderHook(
      () => ({ deletion: useDeleteBranchesMutation(), paginated: useGetBranchesPaginated() }),
      { wrapper }
    );
    await expect.poll(() => names(result.current.paginated.data?.pages.flat())).toBeDefined();
    await result.current.deletion.mutateAsync({ branches: [listedBranch("feature-1")] });
    await expect.poll(() => names(result.current.paginated.data?.pages.flat())).toEqual([]);
    await expect.poll(() => queryClient.isFetching()).toBe(0);
    vi.mocked(getBranchesFromApi).mockClear();
    vi.mocked(getBranchesFromApi).mockResolvedValue(branchesResponse([]));

    // WHEN
    await vi.advanceTimersByTimeAsync(30_000);

    // THEN
    expect(getBranchesFromApi).toHaveBeenCalledTimes(1);
  });

  test("reloads the branches and leaves none when the server refuses every deletion", async () => {
    // GIVEN
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [],
      refused: [{ name: "feature-1", reason: "Deletion refused" }],
    });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({ branches: [listedBranch("feature-1")] });

    // THEN
    const reloads = invalidateSpy.mock.calls.filter(([filters]) => filters?.refetchType !== "none");
    expect(reloads).toEqual([
      [{ queryKey: branchesQueryKeys.all, exact: true }],
      [{ queryKey: branchesQueryKeys.lists() }],
      [{ queryKey: branchesQueryKeys.counts() }],
    ]);
    expect(onBranchesDeleted).not.toHaveBeenCalled();
    expect(listedNames()).toEqual(["feature-1", "feature-2"]);
  });

  test("reports a deletion whose task fails", async () => {
    // GIVEN
    vi.mocked(hasTaskFailed).mockResolvedValue(true);
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ id: "id-of-feature-1", name: "feature-1", taskId: "task-1" }],
      refused: [],
    });
    const { result } = await renderHook(() => useDeleteBranchesMutation(), { wrapper });

    // WHEN
    await result.current.mutateAsync({ branches: [listedBranch("feature-1")] });

    // THEN
    await expect
      .poll(toastedMessages)
      .toEqual([
        "Failed to delete branch: feature-1. The deletion started but did not finish. Open the task list for details.",
      ]);
  });
});
