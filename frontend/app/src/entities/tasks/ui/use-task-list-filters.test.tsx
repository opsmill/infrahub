import { beforeEach, describe, expect, test } from "vitest";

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
  beforeEach(() => {
    window.history.replaceState(null, "", window.location.pathname);
  });

  test("turns the url filters into the request filters of the list and its count", async () => {
    setUrlFilters([
      { name: "state__value", value: "COMPLETED" },
      { name: "workflow_type__value", value: "INTERNAL" },
      { name: "workflow__value", value: "clean-up-deadlocks" },
      { name: "expected_start_after__value", value: "2026-11-30T15:00:00+00:00" },
    ]);

    const component = await render(<Probe />);

    await expect.element(component.getByTestId("request-filters")).toHaveTextContent(
      JSON.stringify({
        state: "COMPLETED",
        workflowType: ["INTERNAL"],
        workflow: ["clean-up-deadlocks"],
        expectedStartAfter: "2026-11-30T15:00:00+00:00",
      })
    );
  });

  test("prefers the node of the page over the node filter", async () => {
    setUrlFilters([{ name: "node__value", value: "node-from-filter" }]);

    const component = await render(<Probe relatedNodeId="node-of-page" />);

    await expect
      .element(component.getByTestId("request-filters"))
      .toHaveTextContent(JSON.stringify({ relatedNodeIds: ["node-of-page"] }));
  });
});
