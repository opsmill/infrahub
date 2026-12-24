import { QueryClientProvider, useQuery } from "@tanstack/react-query";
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
import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { deleteBranch } from "@/entities/branches/domain/use-cases/delete-branch";
import { getAllBranches } from "@/entities/branches/domain/use-cases/get-branches";
import { branchesState } from "@/entities/branches/stores";
import { BranchDeleteButton } from "@/entities/branches/ui/branch-delete-button";
import { BranchesProvider } from "@/entities/branches/ui/branches-provider";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";

import { render } from "../../../tests/components/render";
import { generateBranch } from "../../../tests/fake/branch";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/branches/domain/use-cases/delete-branch");
vi.mock("@/entities/branches/domain/use-cases/get-branches");
vi.mock("@/entities/branches/ui/branch-details/branch-details-header", () => ({
  BranchDetailsHeader: () => null,
}));
vi.mock("@/entities/branches/ui/branch-tabs", () => ({ BranchTabs: () => null }));
vi.mock("@/entities/nodes/object/ui/queries/get-objects-count.query");

const main = generateBranch({ id: "main", name: "main", is_default: true });
const feature = generateBranch({ id: "feature", name: "feature" });

const initialUrl = window.location.pathname + window.location.search;
const initialBranches = store.get(branchesState);
const currentUrl = () => window.location.pathname + window.location.search;
const wait = (duration: number) => new Promise((resolve) => setTimeout(resolve, duration));

// Answers later than the branch list, like the other branch queries of the details page.
function DetailsTab() {
  useQuery({
    queryKey: [...branchesQueryKeys.all, "slow"],
    queryFn: async () => {
      await wait(200);
      return null;
    },
  });

  return <BranchDeleteButton branch={feature} />;
}

const renderBranchDetailsPage = async () => {
  const router = createBrowserRouter([
    {
      path: "",
      element: (
        <>
          <ToastContainer transition={Slide} />
          <BranchesProvider>
            <Outlet />
          </BranchesProvider>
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
    vi.mocked(getAllBranches).mockImplementation(async () => {
      store.set(branchesState, serverBranches);
      return serverBranches;
    });
    window.history.replaceState(null, "", "/branches/feature?branch=feature");
  });

  afterEach(() => {
    queryClient.clear();
    store.set(branchesState, initialBranches);
    vi.resetAllMocks();
    window.history.replaceState(null, "", initialUrl);
  });

  test("replaces the page with the branch list once the selected branch is deleted", async () => {
    // GIVEN
    vi.mocked(deleteBranch).mockImplementation(async ({ name }) => {
      serverBranches = [main];
      return name;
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

  test("reports no missing branch when the list reloads while the selected branch is being deleted", async () => {
    // GIVEN
    let answerDeletion = () => {};
    vi.mocked(deleteBranch).mockImplementation(({ name }) => {
      serverBranches = [main];
      return new Promise((resolve) => {
        answerDeletion = () => resolve(name);
      });
    });
    const historyLength = window.history.length;
    const { component, router } = await renderBranchDetailsPage();
    await component.getByRole("button", { name: "Delete" }).click();
    await component.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
    await expect.poll(() => queryClient.isMutating()).toBe(1);

    // WHEN
    await queryClient.invalidateQueries({ queryKey: branchesQueryKeys.all });
    await wait(300);
    answerDeletion();

    // THEN
    await expect.element(component.getByRole("heading", { name: "Branch list" })).toBeVisible();
    await expect.poll(() => queryClient.isFetching() + queryClient.isMutating()).toBe(0);
    expect(currentUrl()).toBe("/branches");
    expect(window.history.length).toBe(historyLength);
    expect(component.getByText(/not found/).query()).toBeNull();
    router.dispose();
  });
});
