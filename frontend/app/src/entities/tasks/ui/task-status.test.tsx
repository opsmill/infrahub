import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createStore, Provider } from "jotai";
import { NuqsAdapter } from "nuqs/adapters/react-router/v7";
import { createBrowserRouter, Link, RouterProvider } from "react-router";
import { describe, expect, test, vi } from "vitest";
import { render } from "vitest-browser-react";

import { QSP } from "@/shared/config/qsp";
import { SelectionNavigationProvider, useSelectionQuery } from "@/shared/routing/navigation";

import { branchesState } from "@/entities/branches/stores";
import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import { getBranchTaskStatusFromApi } from "@/entities/tasks/api/get-branch-task-status-from-api";
import { useBranchTaskUrls } from "@/entities/tasks/ui/routing/task-urls";

import { renderOnWorkingBranch } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";
import { generateBranch } from "../../../../tests/fake/branch";
import { deferred } from "../../../../tests/helpers/deferred";
import { TaskStatus } from "./task-status";

vi.mock("@/entities/tasks/api/get-branch-task-status-from-api");

describe("TaskStatus", () => {
  const getBranchTaskStatusFromApiMock = vi.mocked(getBranchTaskStatusFromApi);

  test("renders task status with pulse when tasks are running", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    getBranchTaskStatusFromApiMock.mockResolvedValue({
      data: { InfrahubTaskBranchStatus: { count: 1 } },
    } as Awaited<ReturnType<typeof getBranchTaskStatusFromApi>>);

    // WHEN
    const component = await renderOnWorkingBranch(<TaskStatus />, branch);

    // THEN
    const taskButton = component.getByRole("link", { name: "Tasks running on this branch" });
    await expect.element(taskButton).toBeVisible();
    await expect
      .element(taskButton)
      .toHaveAttribute("href", expect.stringContaining(encodeURIComponent("branch__value")));
    await expect
      .element(taskButton)
      .toHaveAttribute("href", expect.stringContaining(encodeURIComponent(branch.name)));
    await expect.element(component.getByTestId("pulse")).toBeVisible();
    await initPointerTracking(component.locator);
    await taskButton.hover();
    await expect
      .element(component.getByRole("tooltip", { name: "Tasks running on this branch" }))
      .toBeVisible();
  });

  test("renders task status without pulse when no tasks are running", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    getBranchTaskStatusFromApiMock.mockResolvedValue({
      data: { InfrahubTaskBranchStatus: { count: 0 } },
    } as Awaited<ReturnType<typeof getBranchTaskStatusFromApi>>);

    // WHEN
    const component = await renderOnWorkingBranch(<TaskStatus />, branch);

    // THEN
    const taskButton = component.getByRole("link", { name: "View branch tasks" });
    await expect.element(taskButton).toBeVisible();
    await initPointerTracking(component.locator);
    await taskButton.hover();
    await expect
      .element(component.getByRole("tooltip", { name: "View branch tasks" }))
      .toBeVisible();
    expect(component.getByTestId("pulse").query()).toBeNull();
  });

  test("links to the tasks page with the current branch, not the branch in the URL", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1", is_default: false });
    getBranchTaskStatusFromApiMock.mockResolvedValue({
      data: { InfrahubTaskBranchStatus: { count: 0 } },
    } as Awaited<ReturnType<typeof getBranchTaskStatusFromApi>>);

    // WHEN
    const component = await renderOnWorkingBranch(<TaskStatus />, branch);

    // THEN
    await expect
      .element(component.getByRole("link", { name: "View branch tasks" }))
      .toHaveAttribute("href", expect.stringContaining("branch=branch1"));
  });

  test("omits the branch query param when the current branch is the default one", async () => {
    // GIVEN
    const branch = generateBranch({ name: "main", is_default: true });
    getBranchTaskStatusFromApiMock.mockResolvedValue({
      data: { InfrahubTaskBranchStatus: { count: 0 } },
    } as Awaited<ReturnType<typeof getBranchTaskStatusFromApi>>);

    // WHEN
    const component = await renderOnWorkingBranch(<TaskStatus />, branch);

    // THEN
    await expect
      .element(component.getByRole("link", { name: "View branch tasks" }))
      .toHaveAttribute("href", expect.not.stringContaining("branch="));
  });

  test("renders error icon with tooltip when query fails", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    getBranchTaskStatusFromApiMock.mockResolvedValue({
      data: null!,
      error: {} as any,
    } as unknown as Awaited<ReturnType<typeof getBranchTaskStatusFromApi>>);

    // WHEN
    const component = await renderOnWorkingBranch(<TaskStatus />, branch);

    // THEN
    await expect
      .element(component.getByRole("link", { name: "Error checking task status" }))
      .toBeVisible();
  });
});

test.each(["next", null])(
  "uses the pending branch %s for the task shortcut and its filter",
  async (next) => {
    const initialUrl = window.location.href;
    window.history.replaceState(null, "", "/home?branch=work");
    const work = generateBranch({ name: "work" });
    const primary = generateBranch({ name: "primary", is_default: true });
    const store = createStore();
    store.set(branchesState, [work, generateBranch({ name: "next" })]);
    const pending = deferred<null>();
    vi.mocked(getBranchTaskStatusFromApi, { partial: true }).mockResolvedValue({
      data: { InfrahubTaskBranchStatus: { count: 0 } },
    });
    function Home() {
      const [, setBranch] = useSelectionQuery(QSP.BRANCH);
      const viewed = useBranchTaskUrls("work");
      return (
        <>
          <Link to="/slow?branch=work">Slow</Link>
          <button type="button" onClick={() => setBranch(next)}>
            Switch
          </button>
          <Link to={viewed.list()}>Viewed branch</Link>
          <TaskStatus />
        </>
      );
    }
    const router = createBrowserRouter([
      {
        path: "/home",
        element: (
          <CurrentBranchProvider value={{ currentBranch: work, setCurrentBranch: vi.fn() }}>
            <Home />
          </CurrentBranchProvider>
        ),
      },
      { path: "/slow", loader: () => pending.promise, element: <div /> },
    ]);
    const client = new QueryClient();
    try {
      const page = await render(
        <NuqsAdapter>
          <Provider store={store}>
            <QueryClientProvider client={client}>
              <SelectionNavigationProvider router={router}>
                <RouterProvider router={router} />
              </SelectionNavigationProvider>
            </QueryClientProvider>
          </Provider>
        </NuqsAdapter>
      );
      await page.getByText("Slow").click();
      await expect.poll(() => router.state.navigation.state).toBe("loading");
      await page.getByText("Switch").click();
      if (next === null) {
        await expect
          .element(page.getByRole("link", { name: "View branch tasks" }))
          .not.toBeInTheDocument();
        store.set(branchesState, [primary, work]);
      }
      const expected = next ?? primary.name;
      await expect.poll(() => getBranchTaskStatusFromApi).toHaveBeenCalledWith(expected);
      for (const [label, branch, filter] of [
        ["View branch tasks", next, expected],
        ["Viewed branch", "work", "work"],
      ] as const) {
        const link = page.getByRole("link", { name: label });
        await expect.element(link).toBeVisible();
        const url = new URL(link.element().getAttribute("href") ?? "", window.location.origin);
        expect(url.searchParams.get(QSP.BRANCH)).toBe(branch);
        expect(url.searchParams.get(QSP.FILTER)).toBe(
          JSON.stringify([{ name: "branch__value", value: filter }])
        );
      }
    } finally {
      pending.resolve(null);
      router.dispose();
      client.clear();
      window.history.replaceState(null, "", initialUrl);
    }
  }
);
