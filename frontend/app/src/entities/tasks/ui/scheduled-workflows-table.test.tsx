import { describe, expect, test } from "vitest";

import type { ScheduledWorkflow } from "@/entities/tasks/domain/model/scheduled-workflow";
import { ScheduledWorkflowsTable } from "@/entities/tasks/ui/scheduled-workflows-table";

import { render } from "../../../../tests/components/render";

const WINDOW_START = "2026-11-30T12:00:00+00:00";
const WINDOW_END = "2026-12-01T12:00:00+00:00";

const generateWorkflow = (overrides: Partial<ScheduledWorkflow> = {}): ScheduledWorkflow => ({
  name: "clean-up-deadlocks",
  schedules: ["* * * * *"],
  paused: false,
  failedCount: 0,
  cancelledCount: 0,
  windowStart: WINDOW_START,
  windowEnd: WINDOW_END,
  latestRun: {
    id: "run-1",
    state: "COMPLETED",
    expectedStartTime: "2026-12-01T11:59:00+00:00",
    startTime: "2026-12-01T11:59:01+00:00",
  },
  ...overrides,
});

describe("ScheduledWorkflowsTable", () => {
  test("says the state of a latest run without a state is unknown", async () => {
    const component = await render(
      <ScheduledWorkflowsTable
        workflows={[
          generateWorkflow({
            latestRun: {
              id: "run-1",
              state: null,
              expectedStartTime: "2026-12-01T11:59:00+00:00",
              startTime: null,
            },
          }),
        ]}
      />
    );

    await expect.element(component.getByText("Unknown")).toBeVisible();
    await expect
      .element(component.getByTestId("scheduled-workflow-name"))
      .toHaveTextContent("clean-up-deadlocks");
  });

  test("says a flow that has never run has no run yet", async () => {
    const component = await render(
      <ScheduledWorkflowsTable
        workflows={[generateWorkflow({ name: "anonymous_telemetry_send", latestRun: null })]}
      />
    );

    await expect.element(component.getByText("No run yet")).toBeVisible();
  });

  test("shows zero counts as 0 without the failure style", async () => {
    const component = await render(<ScheduledWorkflowsTable workflows={[generateWorkflow()]} />);

    await expect.element(component.getByRole("cell", { name: "0" }).first()).toBeVisible();
    await expect
      .element(component.getByTestId("scheduled-workflow-failures"))
      .not.toBeInTheDocument();
  });

  test("shows failed and cancelled counts with the failure style", async () => {
    const component = await render(
      <ScheduledWorkflowsTable
        workflows={[generateWorkflow({ failedCount: 2, cancelledCount: 57 })]}
      />
    );

    const failures = component.getByTestId("scheduled-workflow-failures");
    await expect.element(failures.nth(0)).toHaveTextContent("2");
    await expect.element(failures.nth(1)).toHaveTextContent("57");
  });

  test("links a row to the flow's runs of the summary window", async () => {
    const component = await render(<ScheduledWorkflowsTable workflows={[generateWorkflow()]} />);

    const link = component.getByRole("link").first();
    const href = decodeURIComponent(link.element().getAttribute("href") ?? "");
    expect(href).toContain('{"name":"workflow__value","value":"clean-up-deadlocks"}');
    expect(href).toContain('{"name":"workflow_type__value","value":"INTERNAL"}');
    expect(href).toContain(`{"name":"expected_start_after__value","value":"${WINDOW_START}"}`);
    expect(href).toContain(`{"name":"expected_start_before__value","value":"${WINDOW_END}"}`);
  });

  test("links the latest run to its details page", async () => {
    const component = await render(<ScheduledWorkflowsTable workflows={[generateWorkflow()]} />);

    const latestRunLink = component.getByRole("link").nth(2);
    expect(latestRunLink.element().getAttribute("href")).toMatch(/\/tasks\/run-1$/);
  });

  test("marks a paused schedule", async () => {
    const component = await render(
      <ScheduledWorkflowsTable workflows={[generateWorkflow({ paused: true })]} />
    );

    await expect.element(component.getByText("Paused")).toBeVisible();
  });
});
