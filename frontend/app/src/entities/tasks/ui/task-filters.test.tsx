import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { QSP } from "@/shared/config/qsp";

import { TaskFilters } from "@/entities/tasks/ui/task-filters";

import { render } from "../../../../tests/components/render";

const readUrlFilters = () =>
  JSON.parse(new URLSearchParams(window.location.search).get(QSP.FILTER) ?? "[]");

describe("TaskFilters", () => {
  beforeEach(() => {
    const filters = JSON.stringify([
      { name: "workflow__value", value: "clean-up-deadlocks" },
      { name: "workflow_type__value", value: "INTERNAL" },
      { name: "expected_start_after__value", value: "2026-11-30T15:00:00+00:00" },
      { name: "expected_start_before__value", value: "2026-12-01T15:00:00+00:00" },
    ]);
    const pagination = JSON.stringify({ limit: 10, offset: 10 });
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}?${QSP.FILTER}=${encodeURIComponent(filters)}&${QSP.PAGINATION}=${encodeURIComponent(pagination)}`
    );
  });

  afterEach(() => {
    window.history.replaceState(null, "", window.location.pathname);
  });

  test("keeps the flow and period limits when the operator applies another filter", async () => {
    // GIVEN
    const component = await render(<TaskFilters />);

    // WHEN
    await component.getByTestId("apply-filters").click();
    await component.getByRole("button", { name: "Apply filters" }).click();

    // THEN
    await vi.waitFor(() =>
      expect(readUrlFilters()).toEqual([
        { name: "workflow_type__value", value: "INTERNAL" },
        { name: "workflow__value", value: "clean-up-deadlocks" },
        { name: "expected_start_after__value", value: "2026-11-30T15:00:00+00:00" },
        { name: "expected_start_before__value", value: "2026-12-01T15:00:00+00:00" },
      ])
    );
  });

  test("drops the flow and period limits when the operator picks a type other than Internal", async () => {
    // GIVEN
    const component = await render(<TaskFilters />);

    // WHEN
    await component.getByTestId("apply-filters").click();
    await component.getByLabelText("Workflow type").click();
    await component.getByRole("option", { name: "Core" }).click();
    await component.getByRole("button", { name: "Apply filters" }).click();

    // THEN
    await vi.waitFor(() =>
      expect(readUrlFilters()).toEqual([{ name: "workflow_type__value", value: "CORE" }])
    );
  });
});
