import { afterEach, describe, expect, test } from "vitest";

import { QSP } from "@/shared/config/qsp";

import { useTaskListFilters } from "@/entities/tasks/ui/use-task-list-filters";

import { render } from "../../../../tests/components/render";

const Probe = ({ relatedNodeId }: { relatedNodeId?: string }) => {
  const { requestFilters } = useTaskListFilters(relatedNodeId);

  return <pre data-testid="request-filters">{JSON.stringify(requestFilters)}</pre>;
};

const setUrlFilters = (filters: Array<{ name: string; value: string }>) => {
  window.history.replaceState(
    null,
    "",
    `${window.location.pathname}?${QSP.FILTER}=${encodeURIComponent(JSON.stringify(filters))}`
  );
};

describe("useTaskListFilters", () => {
  afterEach(() => {
    window.history.replaceState(null, "", window.location.pathname);
  });

  test("turns the url filters into the request filters of the list and its count", async () => {
    // GIVEN
    setUrlFilters([
      { name: "state__value", value: "COMPLETED" },
      { name: "workflow_type__value", value: "INTERNAL" },
      { name: "workflow__value", value: "clean-up-deadlocks" },
      { name: "expected_start__after", value: "2026-11-30T15:00:00+00:00" },
    ]);

    // WHEN
    const component = await render(<Probe />);

    // THEN
    await expect.element(component.getByTestId("request-filters")).toHaveTextContent(
      JSON.stringify({
        state: "COMPLETED",
        workflowType: ["INTERNAL"],
        workflow: ["clean-up-deadlocks"],
        expectedStartAfter: "2026-11-30T15:00:00+00:00",
      })
    );
  });

  test("requests every workflow type when the type is All", async () => {
    // GIVEN
    setUrlFilters([{ name: "workflow_type__value", value: "ALL" }]);

    // WHEN
    const component = await render(<Probe />);

    // THEN
    await expect
      .element(component.getByTestId("request-filters"))
      .toHaveTextContent(JSON.stringify({ workflowType: ["CORE", "USER", "INTERNAL"] }));
  });

  test("leaves out a workflow type or a period limit that the api would reject", async () => {
    // GIVEN
    setUrlFilters([
      { name: "workflow_type__value", value: "NOT-A-TYPE" },
      { name: "expected_start__after", value: "not-a-date" },
      { name: "expected_start__before", value: "2026-12-01T15:00:00" },
    ]);

    // WHEN
    const component = await render(<Probe />);

    // THEN
    await expect.element(component.getByTestId("request-filters")).toHaveTextContent("{}");
  });

  test("passes the end of the period on with its start", async () => {
    // GIVEN
    setUrlFilters([
      { name: "expected_start__after", value: "2026-11-30T15:00:00Z" },
      { name: "expected_start__before", value: "2026-12-01T15:00:00+00:00" },
    ]);

    // WHEN
    const component = await render(<Probe />);

    // THEN
    await expect.element(component.getByTestId("request-filters")).toHaveTextContent(
      JSON.stringify({
        expectedStartAfter: "2026-11-30T15:00:00Z",
        expectedStartBefore: "2026-12-01T15:00:00+00:00",
      })
    );
  });

  test("prefers the node of the page over the node filter", async () => {
    // GIVEN
    setUrlFilters([{ name: "node__value", value: "node-from-filter" }]);

    // WHEN
    const component = await render(<Probe relatedNodeId="node-of-page" />);

    // THEN
    await expect
      .element(component.getByTestId("request-filters"))
      .toHaveTextContent(JSON.stringify({ relatedNodeIds: ["node-of-page"] }));
  });
});
