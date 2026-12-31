import { QueryClientProvider } from "@tanstack/react-query";
import { Provider } from "jotai";
import { NuqsAdapter } from "nuqs/adapters/react-router/v7";
import type React from "react";
import { createBrowserRouter, Outlet, RouterProvider } from "react-router";
import { Slide, ToastContainer } from "react-toastify";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { Component as BranchDetailsPage } from "@/pages/branches/details";

import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { clearSessionCache } from "@/entities/authentication/ui/queries/clear-session-cache";
import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { deleteBranches } from "@/entities/branches/domain/use-cases/delete-branches";
import { getBranchActionState } from "@/entities/branches/domain/use-cases/get-branch-action-state";
import { getBranchDetails } from "@/entities/branches/domain/use-cases/get-branch-details";
import { fetchAllBranches } from "@/entities/branches/domain/use-cases/get-branches";
import { mergeBranch } from "@/entities/branches/domain/use-cases/merge-branch";
import { branchesState } from "@/entities/branches/stores";
import { BranchDetails } from "@/entities/branches/ui/branch-details";
import { BranchesProvider } from "@/entities/branches/ui/branches-provider";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { useBranchDetailsOutlet } from "@/entities/branches/ui/routing/use-branch-details-outlet";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";
import { ConfigContext } from "@/entities/config/ui/config-provider";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { hasTaskFailed } from "@/entities/tasks/domain/use-cases/has-task-failed";
import { isTaskFinished } from "@/entities/tasks/domain/use-cases/is-task-finished";

import { render } from "../../../tests/components/render";
import { generateBranch } from "../../../tests/fake/branch";
import { generateConfig } from "../../../tests/fake/config";
import { deferred } from "../../../tests/helpers/deferred";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/domain/use-cases/delete-branches");
vi.mock("@/entities/branches/domain/use-cases/get-branch-details");
vi.mock("@/entities/branches/domain/use-cases/get-branches");
vi.mock("@/entities/branches/ui/branch-details/branch-details-header", () => ({
  BranchDetailsHeader: () => null,
}));
vi.mock("@/entities/branches/domain/use-cases/merge-branch");
vi.mock("@/entities/branches/domain/use-cases/get-branch-action-state");
vi.mock("@/entities/branches/ui/branch-propose-change-button", () => ({
  BranchProposeChangeButton: () => null,
}));
vi.mock("@/entities/branches/ui/branch-rebase-button", () => ({ BranchRebaseButton: () => null }));
vi.mock("@/entities/branches/ui/branch-tabs", () => ({ BranchTabs: () => null }));
vi.mock("@/entities/branches/ui/branch-validate-button", () => ({
  BranchValidateButton: () => null,
}));
vi.mock("@/entities/nodes/object/ui/queries/get-objects-count.query");
vi.mock("@/entities/repository/ui/branch-repositories/branch-repositories-card", () => ({
  BranchRepositoriesCard: () => null,
}));
vi.mock("@/entities/tasks/domain/use-cases/has-task-failed");
vi.mock("@/entities/tasks/domain/use-cases/is-task-finished");
vi.mock("@/entities/tasks/ui/branch-tasks/branch-tasks-card", () => ({
  BranchTasksCard: () => null,
}));

const main = generateBranch({ id: "main", name: "main", is_default: true });
const feature = generateBranch({ id: "feature", name: "feature" });

const initialUrl = window.location.pathname + window.location.search;
const initialBranches = store.get(branchesState);
const currentUrl = () => window.location.pathname + window.location.search;
// A server that answers at once would beat React to rendering the new URL.
const SERVER_DELAY_MS = 20;
const wait = (duration: number) => new Promise((resolve) => setTimeout(resolve, duration));

function DetailsTab() {
  const { branch } = useBranchDetailsOutlet();
  return <BranchDetails branchName={branch.name} />;
}

const renderBranchDetailsPage = async () => {
  const config = generateConfig();
  config.main.delete_branch_after_merge = true;
  const router = createBrowserRouter([
    {
      path: "",
      element: (
        <>
          <ToastContainer transition={Slide} />
          <ConfigContext value={config}>
            <BranchesProvider>
              <Outlet />
            </BranchesProvider>
          </ConfigContext>
        </>
      ),
      children: [
        {
          path: "/branches/:branchName",
          element: <BranchDetailsPage />,
          children: [{ index: true, element: <DetailsTab /> }],
        },
        {
          path: "/branches",
          lazy: async () => {
            await wait(100);
            return { Component: () => <h1>Branch list</h1> };
          },
        },
        { path: "*", element: <h1>Home</h1> },
      ],
    },
  ]);

  const component = await render(<RouterProvider router={router} />, {
    wrapper: ({ children }: { children: React.ReactNode }) => (
      <NuqsAdapter>
        <Provider store={store}>
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        </Provider>
      </NuqsAdapter>
    ),
  });

  return { component, router };
};

describe("Branch details page", () => {
  let serverBranches: BranchListItem[];

  beforeEach(() => {
    serverBranches = [main, feature];
    store.set(branchesState, serverBranches);
    vi.mocked(useAuth).mockReturnValue({ isAuthenticated: true } as ReturnType<typeof useAuth>);
    vi.mocked(useObjectsCount).mockReturnValue({
      data: 0,
      isLoading: false,
    } as unknown as ReturnType<typeof useObjectsCount>);
    vi.mocked(fetchAllBranches).mockImplementation(async () => {
      await wait(SERVER_DELAY_MS);
      return serverBranches;
    });
    vi.mocked(getBranchDetails).mockResolvedValue(feature);
    vi.mocked(getBranchActionState).mockResolvedValue({ ongoingTaskCount: 0 });
    vi.mocked(isTaskFinished).mockResolvedValue(true);
    vi.mocked(hasTaskFailed).mockResolvedValue(false);
    window.history.replaceState(null, "", "/branches/feature?branch=feature");
  });

  afterEach(() => {
    queryClient.clear();
    store.set(branchesState, initialBranches);
    store.set(deletingBranchIdsState, []);
    vi.resetAllMocks();
    window.history.replaceState(null, "", initialUrl);
  });

  test("replaces the merged branch page when automatic deletion is enabled", async () => {
    vi.mocked(mergeBranch).mockResolvedValue({ ok: true, taskId: "task-1" });
    const historyLength = window.history.length;
    const { component, router } = await renderBranchDetailsPage();
    try {
      await component.getByRole("button", { name: "Merge" }).click();
      await expect.element(component.getByRole("heading", { name: "Branch list" })).toBeVisible();
      expect(currentUrl()).toBe("/branches");
      expect(window.history.length).toBe(historyLength);
      await expect.poll(() => hasTaskFailed).toHaveBeenCalledOnce();
    } finally {
      router.dispose();
    }
  });

  test("does not leave the page when the server refuses a merge", async () => {
    vi.mocked(mergeBranch).mockResolvedValue({ ok: false, taskId: null });
    const { component, router } = await renderBranchDetailsPage();
    try {
      const merge = component.getByRole("button", { name: "Merge" });
      await merge.click();
      await expect
        .element(component.getByText("The server did not accept the branch merge."))
        .toBeVisible();
      await expect.element(merge).toBeEnabled();
      expect(currentUrl()).toBe("/branches/feature?branch=feature");
    } finally {
      router.dispose();
    }
  });

  test("a merge accepted after sign-out cannot redirect or show the old request", async () => {
    const accepted = deferred<Awaited<ReturnType<typeof mergeBranch>>>();
    vi.mocked(mergeBranch).mockReturnValue(accepted.promise);
    const { component, router } = await renderBranchDetailsPage();
    try {
      const merge = component.getByRole("button", { name: "Merge" });
      await merge.click();
      await expect.poll(() => mergeBranch).toHaveBeenCalledOnce();
      clearSessionCache(queryClient);
      accepted.resolve({ ok: true, taskId: "previous-task" });
      await expect.element(merge).toBeEnabled();
      expect(currentUrl()).toBe("/branches/feature?branch=feature");
      expect(component.getByText(/Branch merge requested/).query()).toBeNull();
      expect(isTaskFinished).not.toHaveBeenCalled();
    } finally {
      router.dispose();
    }
  });

  test("a delayed merge leaves a different cached branch open and ready to merge", async () => {
    const other = generateBranch({ id: "other", name: "other" });
    serverBranches.push(other);
    store.set(branchesState, [...serverBranches]);
    vi.mocked(getBranchDetails).mockImplementation(async ({ branchName }) =>
      branchName === "other" ? other : feature
    );
    queryClient.setQueryData(branchesQueryKeys.details({ branchName: "other" }), other);
    const accepted = deferred<Awaited<ReturnType<typeof mergeBranch>>>();
    vi.mocked(mergeBranch).mockReturnValue(accepted.promise);
    const { component, router } = await renderBranchDetailsPage();
    try {
      const merge = component.getByRole("button", { name: "Merge" });
      await merge.click();
      await expect.poll(() => mergeBranch).toHaveBeenCalledOnce();
      await router.navigate("/branches/other?branch=other");
      accepted.resolve({ ok: true, taskId: "task-1" });
      await expect.poll(() => hasTaskFailed).toHaveBeenCalledOnce();
      await expect.element(merge).toBeEnabled();
      expect(currentUrl()).toBe("/branches/other?branch=other");
    } finally {
      router.dispose();
    }
  });

  test("replaces the page with the branch list once the server accepts the deletion", async () => {
    // GIVEN
    vi.mocked(deleteBranches).mockImplementation(async () => {
      serverBranches = [main];
      return { accepted: [{ id: "feature", name: "feature", taskId: "task-1" }], refused: [] };
    });
    const historyLength = window.history.length;
    const { component, router } = await renderBranchDetailsPage();
    await component.getByRole("button", { name: "Delete" }).click();

    // WHEN
    await component.getByRole("dialog").getByRole("button", { name: "Delete" }).click();

    // THEN
    await expect.element(component.getByRole("heading", { name: "Branch list" })).toBeVisible();
    await expect.poll(() => queryClient.isFetching() + queryClient.isMutating()).toBe(0);
    expect(currentUrl()).toBe("/branches");
    expect(window.history.length).toBe(historyLength);
    expect(component.getByText(/not found/).query()).toBeNull();
    router.dispose();
  });

  test("does not open the deleted branch again while the server still lists it", async () => {
    // GIVEN
    vi.mocked(isTaskFinished).mockResolvedValue(false);
    vi.mocked(deleteBranches).mockResolvedValue({
      accepted: [{ id: "feature", name: "feature", taskId: "task-1" }],
      refused: [],
    });
    const { component, router } = await renderBranchDetailsPage();
    await component.getByRole("button", { name: "Delete" }).click();
    await component.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
    await expect.element(component.getByRole("heading", { name: "Branch list" })).toBeVisible();

    // WHEN
    await router.navigate("/objects/BuiltinTag?branch=feature");

    // THEN
    await expect.element(component.getByText(/feature not found/)).toBeVisible();
    await expect.poll(currentUrl).toBe("/");
    router.dispose();
  });

  test("opens the branch list instead of the page of a branch that is being deleted", async () => {
    // GIVEN
    store.set(deletingBranchIdsState, [feature.id]);
    window.history.replaceState(null, "", "/branches/feature");

    // WHEN
    const { component, router } = await renderBranchDetailsPage();

    // THEN
    await expect.element(component.getByRole("heading", { name: "Branch list" })).toBeVisible();
    expect(currentUrl()).toBe("/branches");
    router.dispose();
  });

  test("shows only that the deletion failed when it fails after the server accepted it", async () => {
    // GIVEN
    vi.mocked(hasTaskFailed).mockResolvedValue(true);
    vi.mocked(deleteBranches).mockImplementation(async () => {
      serverBranches = [main];
      return { accepted: [{ id: "feature", name: "feature", taskId: "task-1" }], refused: [] };
    });
    const { component, router } = await renderBranchDetailsPage();
    await component.getByRole("button", { name: "Delete" }).click();

    // WHEN
    await component.getByRole("dialog").getByRole("button", { name: "Delete" }).click();

    // THEN
    await expect
      .element(component.getByText(/Failed to delete branch: feature. The deletion started/))
      .toBeVisible();
    await expect.poll(() => queryClient.isFetching() + queryClient.isMutating()).toBe(0);
    expect(currentUrl()).toBe("/branches");
    expect(component.getByText(/not found/).query()).toBeNull();
    router.dispose();
  });

  test("keeps the user on the page they opened before the server answered", async () => {
    // GIVEN
    let answerDeletion = () => {};
    vi.mocked(deleteBranches).mockImplementation(
      () =>
        new Promise((resolve) => {
          answerDeletion = () => {
            serverBranches = [main];
            resolve({
              accepted: [{ id: "feature", name: "feature", taskId: "task-1" }],
              refused: [],
            });
          };
        })
    );
    const { component, router } = await renderBranchDetailsPage();
    await component.getByRole("button", { name: "Delete" }).click();
    await component.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
    await router.navigate("/objects/BuiltinTag?branch=feature");
    await expect.element(component.getByRole("heading", { name: "Home" })).toBeVisible();

    // WHEN
    answerDeletion();

    // THEN
    await expect.poll(currentUrl).toBe("/objects/BuiltinTag");
    await expect.poll(() => queryClient.isFetching() + queryClient.isMutating()).toBe(0);
    await expect.element(component.getByRole("heading", { name: "Home" })).toBeVisible();
    expect(currentUrl()).toBe("/objects/BuiltinTag");
    router.dispose();
  });

  test("keeps the details of the branch when neither the deletion nor a reload can reach the server", async () => {
    // GIVEN
    vi.mocked(deleteBranches).mockImplementation(async () => {
      vi.mocked(fetchAllBranches).mockRejectedValue(new TypeError("Failed to fetch"));
      vi.mocked(getBranchDetails).mockRejectedValue(new TypeError("Failed to fetch"));
      return { accepted: [], refused: [{ name: "feature", reason: "Failed to fetch" }] };
    });
    const { component, router } = await renderBranchDetailsPage();
    await component.getByRole("button", { name: "Delete" }).click();

    // WHEN
    await component.getByRole("dialog").getByRole("button", { name: "Delete" }).click();

    // THEN
    await expect
      .element(component.getByText("Failed to delete branch: feature. Failed to fetch"))
      .toBeVisible();
    await expect.poll(() => queryClient.isFetching() + queryClient.isMutating()).toBe(0);
    await expect.element(component.getByRole("button", { name: "Delete" })).toBeVisible();
    expect(currentUrl()).toBe("/branches/feature?branch=feature");
    router.dispose();
  });
});
