import { afterEach, describe, expect, test } from "vitest";

import { QSP } from "@/shared/config/qsp";

import { TaskRunScopeTags } from "@/entities/tasks/ui/task-run-scope-tags";

import { render } from "../../../../tests/components/render";

const STATE_FILTER = { name: "state__value", value: "FAILED" };
const WORKFLOW_FILTER = { name: "workflow__value", value: "clean-up-deadlocks" };
const AFTER_FILTER = { name: "expected_start__after", value: "2026-11-30T12:00:00+00:00" };
const BEFORE_FILTER = { name: "expected_start__before", value: "2026-12-01T12:00:00+00:00" };

const setUrlFilters = (filters: Array<{ name: string; value: string }>) => {
  window.history.replaceState(
    null,
    "",
    `${window.location.pathname}?${QSP.FILTER}=${encodeURIComponent(JSON.stringify(filters))}`
  );
};

const getUrlFilters = () =>
  JSON.parse(new URL(window.location.href).searchParams.get(QSP.FILTER) ?? "[]");

const setUrlSecondPage = () => {
  const url = new URL(window.location.href);
  url.searchParams.set(QSP.PAGINATION, JSON.stringify({ limit: 10, offset: 10 }));
  window.history.replaceState(null, "", url);
};

// A missing pagination parameter means the first page.
const getUrlOffset = () =>
  JSON.parse(new URL(window.location.href).searchParams.get(QSP.PAGINATION) ?? '{"offset":0}')
    .offset;

describe("TaskRunScopeTags", () => {
  afterEach(() => {
    window.history.replaceState(null, "", window.location.pathname);
  });

  test("shows the flow and the period as filter tags", async () => {
    // GIVEN
    setUrlFilters([STATE_FILTER, WORKFLOW_FILTER, AFTER_FILTER, BEFORE_FILTER]);

    // WHEN
    const component = await render(<TaskRunScopeTags />);

    // THEN
    const tags = component.getByRole("row");
    await expect.element(tags.nth(0)).toHaveTextContent("Flowisclean-up-deadlocks");
    expect(tags.elements().map((tag) => tag.textContent)).toEqual([
      "Flowisclean-up-deadlocks",
      expect.stringMatching(/^Expected startafter/),
      expect.stringMatching(/^Expected startbefore/),
    ]);
  });

  test("removes only the flow when its tag is removed", async () => {
    // GIVEN
    setUrlFilters([STATE_FILTER, WORKFLOW_FILTER, AFTER_FILTER, BEFORE_FILTER]);
    const component = await render(<TaskRunScopeTags />);

    // WHEN
    await component.getByRole("row").nth(0).getByRole("button").click();

    // THEN
    await expect.poll(getUrlFilters).toEqual([STATE_FILTER, AFTER_FILTER, BEFORE_FILTER]);
  });

  test("clears only the flow and the period with Clear filters", async () => {
    // GIVEN
    setUrlFilters([STATE_FILTER, WORKFLOW_FILTER, AFTER_FILTER, BEFORE_FILTER]);
    const component = await render(<TaskRunScopeTags />);

    // WHEN
    await component.getByRole("button", { name: "Clear filters" }).click();

    // THEN
    await expect.poll(getUrlFilters).toEqual([STATE_FILTER]);
  });

  test("opens the first page when a tag is removed", async () => {
    // GIVEN
    setUrlFilters([STATE_FILTER, WORKFLOW_FILTER, AFTER_FILTER, BEFORE_FILTER]);
    setUrlSecondPage();
    const component = await render(<TaskRunScopeTags />);

    // WHEN
    await component.getByRole("row").nth(0).getByRole("button").click();

    // THEN
    await expect.poll(getUrlFilters).toEqual([STATE_FILTER, AFTER_FILTER, BEFORE_FILTER]);
    expect(getUrlOffset()).toBe(0);
  });

  test("opens the first page with Clear filters", async () => {
    // GIVEN
    setUrlFilters([STATE_FILTER, WORKFLOW_FILTER, AFTER_FILTER, BEFORE_FILTER]);
    setUrlSecondPage();
    const component = await render(<TaskRunScopeTags />);

    // WHEN
    await component.getByRole("button", { name: "Clear filters" }).click();

    // THEN
    await expect.poll(getUrlFilters).toEqual([STATE_FILTER]);
    expect(getUrlOffset()).toBe(0);
  });

  test("shows no tag when the list has no flow or period filter", async () => {
    // GIVEN
    setUrlFilters([STATE_FILTER]);

    // WHEN
    const component = await render(<TaskRunScopeTags />);

    // THEN
    await expect.element(component.getByRole("row")).not.toBeInTheDocument();
  });
});
