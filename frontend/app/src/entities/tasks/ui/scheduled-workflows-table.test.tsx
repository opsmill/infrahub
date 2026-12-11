import { describe, expect, test } from "vitest";

import { ScheduledWorkflowsTable } from "@/entities/tasks/ui/scheduled-workflows-table";

import { render } from "../../../../tests/components/render";
import {
  generateScheduledWorkflow as generateWorkflow,
  SCHEDULED_WINDOW_END as WINDOW_END,
  SCHEDULED_WINDOW_START as WINDOW_START,
} from "../../../../tests/fake/scheduled-workflow";

describe("ScheduledWorkflowsTable", () => {
  test("says the state of a latest run without a state is unknown", async () => {
    // GIVEN
    const workflow = generateWorkflow({
      latestRun: {
        id: "run-1",
        state: null,
        expectedStartTime: "2026-12-01T11:59:00+00:00",
        startTime: null,
      },
    });

    // WHEN
    const component = await render(<ScheduledWorkflowsTable workflows={[workflow]} />);

    // THEN
    await expect.element(component.getByText("Unknown")).toBeVisible();
    await expect
      .element(component.getByTestId("scheduled-workflow-name"))
      .toHaveTextContent("clean-up-deadlocks");
  });

  test("says a flow that has never run has no run yet", async () => {
    // GIVEN
    const workflow = generateWorkflow({ name: "anonymous_telemetry_send", latestRun: null });

    // WHEN
    const component = await render(<ScheduledWorkflowsTable workflows={[workflow]} />);

    // THEN
    await expect.element(component.getByText("No run yet")).toBeVisible();
  });

  test("says a scheduled task without an active schedule has no active schedule", async () => {
    // GIVEN
    const workflow = generateWorkflow({ schedules: [] });

    // WHEN
    const component = await render(<ScheduledWorkflowsTable workflows={[workflow]} />);

    // THEN
    await expect.element(component.getByText("No active schedule")).toBeVisible();
  });

  test("names the length of the summary window in the count columns", async () => {
    // GIVEN
    const workflow = generateWorkflow();

    // WHEN
    const component = await render(
      <ScheduledWorkflowsTable workflows={[workflow]} windowHours={6} />
    );

    // THEN
    await expect
      .element(component.getByRole("columnheader", { name: "Failed (6h)" }))
      .toBeVisible();
    await expect
      .element(component.getByRole("columnheader", { name: "Cancelled (6h)" }))
      .toBeVisible();
  });

  test("shows zero counts as 0 without the failure style", async () => {
    // GIVEN
    const workflow = generateWorkflow();

    // WHEN
    const component = await render(<ScheduledWorkflowsTable workflows={[workflow]} />);

    // THEN
    await expect.element(component.getByRole("cell", { name: "0" }).first()).toBeVisible();
    await expect
      .element(component.getByTestId("scheduled-workflow-failures"))
      .not.toBeInTheDocument();
  });

  test("shows failed and cancelled counts with the failure style", async () => {
    // GIVEN
    const workflow = generateWorkflow({ failedCount: 2, cancelledCount: 57 });

    // WHEN
    const component = await render(<ScheduledWorkflowsTable workflows={[workflow]} />);

    // THEN
    const failures = component.getByTestId("scheduled-workflow-failures");
    await expect.element(failures.nth(0)).toHaveTextContent("2");
    await expect.element(failures.nth(1)).toHaveTextContent("57");
  });

  test("links a row to the flow's runs of the summary window", async () => {
    // GIVEN
    const workflow = generateWorkflow();

    // WHEN
    const component = await render(<ScheduledWorkflowsTable workflows={[workflow]} />);

    // THEN
    const link = component.getByRole("link").first();
    const href = decodeURIComponent(link.element().getAttribute("href") ?? "");
    expect(href).toContain('{"name":"workflow__value","value":"clean-up-deadlocks"}');
    expect(href).toContain('{"name":"workflow_type__value","value":"INTERNAL"}');
    expect(href).toContain(`{"name":"expected_start__after","value":"${WINDOW_START}"}`);
    expect(href).toContain(`{"name":"expected_start__before","value":"${WINDOW_END}"}`);
  });

  test("links the latest run to its details page", async () => {
    // GIVEN
    const workflow = generateWorkflow();

    // WHEN
    const component = await render(<ScheduledWorkflowsTable workflows={[workflow]} />);

    // THEN
    const latestRunLink = component.getByRole("link").nth(2);
    expect(latestRunLink.element().getAttribute("href")).toMatch(/\/tasks\/run-1$/);
  });

  test("says when a schedule runs, next to its cron expression", async () => {
    // GIVEN
    const workflow = generateWorkflow({ schedules: ["*/5 * * * *", "0 0 * * 1"] });

    // WHEN
    const component = await render(<ScheduledWorkflowsTable workflows={[workflow]} />);

    // THEN
    await expect.element(component.getByText("Every 5 minutes")).toBeVisible();
    await expect.element(component.getByText("*/5", { exact: true })).toBeVisible();
    await expect.element(component.getByText("1", { exact: true })).toBeVisible();
    await expect.element(component.getByText("*/5 * * * *")).toBeInTheDocument();
    await expect.element(component.getByText("0 0 * * 1")).toBeInTheDocument();
  });

  test("marks a paused schedule", async () => {
    // GIVEN
    const workflow = generateWorkflow({ paused: true });

    // WHEN
    const component = await render(<ScheduledWorkflowsTable workflows={[workflow]} />);

    // THEN
    await expect.element(component.getByText("Paused")).toBeVisible();
  });
});
