import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { QSP } from "@/shared/config/qsp";

import { useClearTaskRunScope } from "@/entities/tasks/ui/use-clear-task-run-scope";

import { render } from "../../../../tests/components/render";

const Probe = () => {
  const clear = useClearTaskRunScope();

  return (
    <button type="button" onClick={clear}>
      Clear
    </button>
  );
};

const readUrlParam = (name: string) =>
  JSON.parse(new URLSearchParams(window.location.search).get(name) ?? "null");

describe("useClearTaskRunScope", () => {
  beforeEach(() => {
    const filters = JSON.stringify([
      { name: "workflow__value", value: "clean-up-deadlocks" },
      { name: "workflow_type__value", value: "INTERNAL" },
      { name: "expected_start_after__value", value: "2026-11-30T15:00:00+00:00" },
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

  test("removes the flow and period limits and keeps the other filters", async () => {
    // GIVEN
    const component = await render(<Probe />);

    // WHEN
    await component.getByRole("button", { name: "Clear" }).click();

    // THEN
    await vi.waitFor(() =>
      expect(readUrlParam(QSP.FILTER)).toEqual([
        { name: "workflow_type__value", value: "INTERNAL" },
      ])
    );
  });

  test("opens the list without the limits on its first page", async () => {
    // GIVEN
    const component = await render(<Probe />);

    // WHEN
    await component.getByRole("button", { name: "Clear" }).click();

    // THEN
    // The first page is the default, so the url no longer carries a page.
    await vi.waitFor(() => expect(readUrlParam(QSP.PAGINATION)).toBeNull());
  });
});
