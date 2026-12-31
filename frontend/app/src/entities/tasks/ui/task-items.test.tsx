import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { QSP } from "@/shared/config/qsp";
import { store } from "@/shared/stores";

import { branchesState } from "@/entities/branches/stores";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";
import { useGetTaskList } from "@/entities/tasks/ui/queries/get-task-list.query";
import { TaskItems } from "@/entities/tasks/ui/task-items";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";
import { generateTaskListRow } from "../../../../tests/fake/task";

vi.mock("@/entities/tasks/ui/queries/get-task-list.query", async (importOriginal) => ({
  ...(await importOriginal()),
  useGetTaskList: vi.fn(),
}));

const workflowFilter = { name: "workflow__value", value: "clean-up-deadlocks" };
const typeFilter = { name: "workflow_type__value", value: "INTERNAL" };
const afterFilter = { name: "expected_start__after", value: "2026-12-03T12:00:00+00:00" };
const beforeFilter = { name: "expected_start__before", value: "2026-12-04T12:00:00+00:00" };

const setUrlFilters = (filters: Array<{ name: string; value: string }>) => {
  window.history.replaceState(
    null,
    "",
    `${window.location.pathname}?${QSP.FILTER}=${encodeURIComponent(JSON.stringify(filters))}`
  );
};

const readUrlFilters = () =>
  JSON.parse(new URL(window.location.href).searchParams.get(QSP.FILTER) ?? "[]");

const respondWith = (result: Record<string, unknown>) => {
  vi.mocked(useGetTaskList).mockReturnValue({
    data: undefined,
    error: null,
    fetchNextPage: vi.fn(),
    hasNextPage: false,
    isPending: false,
    isFetchingNextPage: false,
    isFetchNextPageError: false,
    isRefetchError: false,
    isRefetching: false,
    refetch: vi.fn(),
    ...result,
  } as unknown as ReturnType<typeof useGetTaskList>);
};

describe("TaskItems", () => {
  const originalUrl = window.location.href;

  afterEach(async () => {
    await cleanup();
    vi.resetAllMocks();
    store.set(branchesState, []);
    store.set(deletingBranchIdsState, []);
    window.history.replaceState(null, "", originalUrl);
  });

  test("shows a readable workflow label for a check run", async () => {
    respondWith({
      data: { pages: [[generateTaskListRow({ workflow: "request-check-definition-run" })]] },
    });

    const component = await render(<TaskItems />);

    await expect
      .element(component.getByRole("cell", { name: "Checks", exact: true }))
      .toBeVisible();
  });

  test("shows every filter of a scheduled task's runs as a tag", async () => {
    // GIVEN
    setUrlFilters([workflowFilter, typeFilter, afterFilter, beforeFilter]);
    respondWith({ data: { pages: [[generateTaskListRow()]] } });

    // WHEN
    const component = await render(<TaskItems />);

    // THEN
    const tags = component.getByRole("grid", { name: "Active filters" }).getByRole("row");
    await expect.element(tags.nth(0)).toBeVisible();
    expect(tags.elements().map((tag) => tag.textContent)).toEqual([
      "Workflowisclean-up-deadlocks",
      "TypeisInternal",
      expect.stringMatching(/^Expected startafterDec 3, 2026/),
      expect.stringMatching(/^Expected startbeforeDec 4, 2026/),
    ]);
  });

  test("removes only the filter of the removed tag", async () => {
    // GIVEN
    setUrlFilters([workflowFilter, typeFilter, afterFilter, beforeFilter]);
    respondWith({ data: { pages: [[generateTaskListRow()]] } });
    const component = await render(<TaskItems />);

    // WHEN
    await component
      .getByRole("grid", { name: "Active filters" })
      .getByRole("row", { name: /^Workflow is clean-up-deadlocks/ })
      .getByRole("button")
      .click();

    // THEN
    await expect.poll(readUrlFilters).toEqual([typeFilter, afterFilter, beforeFilter]);
  });

  test("keeps the type filter when the workflow tag is edited", async () => {
    // GIVEN
    setUrlFilters([workflowFilter, typeFilter, afterFilter, beforeFilter]);
    respondWith({ data: { pages: [[generateTaskListRow()]] } });
    const component = await render(<TaskItems />);

    // WHEN
    await component
      .getByRole("grid", { name: "Active filters" })
      .getByRole("row", { name: /^Workflow is clean-up-deadlocks/ })
      .click();
    const form = component.getByTestId("attribute-filter-form");
    await form.getByRole("textbox").fill("git-repositories-sync");
    await form.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(readUrlFilters)
      .toEqual([
        { name: "workflow__value", value: "git-repositories-sync" },
        typeFilter,
        afterFilter,
        beforeFilter,
      ]);
  });

  test("does not offer a branch that is being deleted in the branch filter", async () => {
    // GIVEN
    store.set(branchesState, [
      generateBranch({ id: "id-1", name: "feature-1" }),
      generateBranch({ id: "id-2", name: "feature-2" }),
    ]);
    store.set(deletingBranchIdsState, ["id-1"]);
    setUrlFilters([{ name: "branch__value", value: "feature-2" }]);
    respondWith({ data: { pages: [[generateTaskListRow()]] } });
    const component = await render(<TaskItems />);

    // WHEN
    await component
      .getByRole("grid", { name: "Active filters" })
      .getByRole("row", { name: /^Branch is feature-2/ })
      .click();

    // THEN
    await expect.element(component.getByRole("option", { name: "feature-2" })).toBeVisible();
    await expect
      .element(component.getByRole("option", { name: "feature-1" }))
      .not.toBeInTheDocument();
  });

  test("shows a task that two pages return once", async () => {
    // GIVEN
    const task = generateTaskListRow();
    respondWith({ data: { pages: [[task], [task, generateTaskListRow({ id: "task-2" })]] } });

    // WHEN
    const component = await render(<TaskItems />);

    // THEN
    await expect.element(component.getByTestId("task-title-cell-task-2")).toBeVisible();
    expect(component.getByTestId("task-title-cell-task-1").elements()).toHaveLength(1);
  });

  test("links each task title to its details", async () => {
    // GIVEN
    respondWith({ data: { pages: [[generateTaskListRow()]] } });

    // WHEN
    const component = await render(<TaskItems />);

    // THEN
    await expect
      .element(component.getByRole("link", { name: "Clean up deadlocks" }))
      .toHaveAttribute("href", "/tasks/task-1");
  });

  test.each(["/objects/InfraDevice/id/tasks", "/proposed-changes/id/tasks"])(
    "keeps task links within %s and drops list filters",
    async (listPath) => {
      // GIVEN
      window.history.replaceState(null, "", `${listPath}/?branch=work&filters=[]`);
      respondWith({ data: { pages: [[generateTaskListRow()]] } });

      // WHEN
      const component = await render(<TaskItems relatedNodeId="id" />);

      // THEN
      await expect
        .element(component.getByRole("link", { name: "Clean up deadlocks" }))
        .toHaveAttribute("href", `${listPath}/task-1?branch=work`);
    }
  );

  test("says on hover of its icon that internal runs are hidden while no type is set", async () => {
    // GIVEN
    respondWith({ data: { pages: [[generateTaskListRow()]] } });
    const component = await render(<TaskItems />);

    // WHEN
    await component.getByRole("button", { name: "Most internal runs are hidden" }).hover();

    // THEN
    await expect
      .element(
        component.getByText(
          "The runs of scheduled tasks and of most other internal tasks are hidden. Set Type to Internal or All to view them."
        )
      )
      .toBeVisible();
  });

  test("leaves out the hidden runs note once a type is set", async () => {
    // GIVEN
    setUrlFilters([typeFilter]);
    respondWith({ data: { pages: [[generateTaskListRow()]] } });

    // WHEN
    const component = await render(<TaskItems />);

    // THEN
    await expect.element(component.getByRole("link", { name: "Clean up deadlocks" })).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Most internal runs are hidden" }))
      .not.toBeInTheDocument();
  });

  test("hides a column from the Columns picker", async () => {
    // GIVEN
    respondWith({ data: { pages: [[generateTaskListRow()]] } });
    const component = await render(<TaskItems />);
    await expect.element(component.getByRole("columnheader", { name: "Branch" })).toBeVisible();

    // WHEN
    await component.getByRole("button", { name: "Columns" }).click();
    await component.getByRole("menuitem", { name: "Branch" }).click();

    // THEN
    await expect
      .element(component.getByRole("columnheader", { name: "Branch" }))
      .not.toBeInTheDocument();
    await expect
      .poll(() => new URL(window.location.href).searchParams.get(QSP.HIDE_COLUMNS))
      .toBe("branch");
  });

  test("hides a column from the menu of its header", async () => {
    // GIVEN
    respondWith({ data: { pages: [[generateTaskListRow()]] } });
    const component = await render(<TaskItems />);

    // WHEN
    await component.getByRole("button", { name: "State", exact: true }).click();
    await component.getByRole("menuitem", { name: "Hide column" }).click();

    // THEN
    await expect
      .element(component.getByRole("columnheader", { name: "State" }))
      .not.toBeInTheDocument();
    await expect
      .poll(() => new URL(window.location.href).searchParams.get(QSP.HIDE_COLUMNS))
      .toBe("state");
  });

  test("says that no task matches when the filters leave none", async () => {
    // GIVEN
    setUrlFilters([typeFilter]);
    respondWith({ data: { pages: [[]] } });

    // WHEN
    const component = await render(<TaskItems />);

    // THEN
    await expect
      .element(component.getByText("No task matches the filters. Change or remove a filter."))
      .toBeVisible();
  });

  test("offers to try again when the first page fails", async () => {
    // GIVEN
    const refetch = vi.fn();
    respondWith({ error: new Error("Task manager unreachable"), refetch });
    const component = await render(<TaskItems />);

    // WHEN
    await component.getByRole("button", { name: "Try again" }).click();

    // THEN
    await expect.element(component.getByText("The tasks could not be loaded.")).toBeVisible();
    expect(refetch).toHaveBeenCalledOnce();
  });
});
