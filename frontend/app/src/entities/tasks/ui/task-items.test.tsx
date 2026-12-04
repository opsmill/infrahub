import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { QSP } from "@/shared/config/qsp";

import { useGetTaskList } from "@/entities/tasks/ui/queries/get-task-list.query";
import { TaskItems } from "@/entities/tasks/ui/task-items";

import { render } from "../../../../tests/components/render";

vi.mock("@/entities/tasks/ui/queries/get-task-list.query", async (importOriginal) => ({
  ...(await importOriginal()),
  useGetTaskList: vi.fn(),
}));

const WORKFLOW_FILTER = { name: "workflow__value", value: "clean-up-deadlocks" };
const TYPE_FILTER = { name: "workflow_type__value", value: "INTERNAL" };
const AFTER_FILTER = { name: "expected_start__after", value: "2026-12-03T12:00:00+00:00" };
const BEFORE_FILTER = { name: "expected_start__before", value: "2026-12-04T12:00:00+00:00" };

const TASK = {
  id: "task-1",
  title: "Clean up deadlocks",
  branch: "main",
  state: "COMPLETED",
  progress: null,
  workflow: "clean-up-deadlocks",
  workflow_type: "INTERNAL",
  updated_at: "2026-12-04T11:00:00+00:00",
  related_nodes: [],
};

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
  afterEach(async () => {
    await cleanup();
    vi.resetAllMocks();
    window.history.replaceState(null, "", window.location.pathname);
  });

  test("shows every filter of a scheduled flow's runs as a tag", async () => {
    // GIVEN
    setUrlFilters([WORKFLOW_FILTER, TYPE_FILTER, AFTER_FILTER, BEFORE_FILTER]);
    respondWith({ data: { pages: [[TASK]] } });

    // WHEN
    const component = await render(<TaskItems />);

    // THEN
    const tags = component.getByRole("grid", { name: "Active filters" }).getByRole("row");
    await expect.element(tags.nth(0)).toBeVisible();
    expect(tags.elements().map((tag) => tag.textContent)).toEqual([
      "Workflowcontainsclean-up-deadlocks",
      "TypecontainsInternal",
      expect.stringMatching(/^Expected startafterDec 3, 2026/),
      expect.stringMatching(/^Expected startbeforeDec 4, 2026/),
    ]);
  });

  test("removes only the filter of the removed tag", async () => {
    // GIVEN
    setUrlFilters([WORKFLOW_FILTER, TYPE_FILTER, AFTER_FILTER, BEFORE_FILTER]);
    respondWith({ data: { pages: [[TASK]] } });
    const component = await render(<TaskItems />);

    // WHEN
    await component
      .getByRole("grid", { name: "Active filters" })
      .getByRole("row", { name: /^Workflow contains clean-up-deadlocks/ })
      .getByRole("button")
      .click();

    // THEN
    await expect.poll(readUrlFilters).toEqual([TYPE_FILTER, AFTER_FILTER, BEFORE_FILTER]);
  });

  test("links each task title to its details", async () => {
    // GIVEN
    respondWith({ data: { pages: [[TASK]] } });

    // WHEN
    const component = await render(<TaskItems />);

    // THEN
    await expect
      .element(component.getByTestId("task-title-cell-task-1").getByRole("link"))
      .toHaveAttribute("href", "/tasks/task-1");
  });

  test("says that no task matches when the filters leave none", async () => {
    // GIVEN
    setUrlFilters([TYPE_FILTER]);
    respondWith({ data: { pages: [[]] } });

    // WHEN
    const component = await render(<TaskItems />);

    // THEN
    await expect.element(component.getByText("No task matches the filters.")).toBeVisible();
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
