import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import type { ScheduledWorkflow } from "@/entities/tasks/domain/model/scheduled-workflow";
import { useGetScheduledWorkflows } from "@/entities/tasks/ui/queries/get-scheduled-workflows.query";

import { render } from "../../../tests/components/render";
import { Component as ScheduledFlowsPage } from "./scheduled";

vi.mock("@/entities/tasks/ui/queries/get-scheduled-workflows.query", async (importOriginal) => ({
  ...(await importOriginal()),
  useGetScheduledWorkflows: vi.fn(),
}));

const workflow: ScheduledWorkflow = {
  name: "clean-up-deadlocks",
  schedules: ["* * * * *"],
  paused: false,
  failedCount: 0,
  cancelledCount: 0,
  windowStart: "2026-11-30T12:00:00+00:00",
  windowEnd: "2026-12-01T12:00:00+00:00",
  latestRun: null,
};

const respondWith = ({
  data,
  error = null,
  isRefetchError = false,
}: {
  data: ScheduledWorkflow[] | undefined;
  error?: Error | null;
  isRefetchError?: boolean;
}) => {
  vi.mocked(useGetScheduledWorkflows).mockReturnValue({
    data,
    error,
    isRefetchError,
    isRefetching: false,
    refetch: vi.fn(),
  } as unknown as ReturnType<typeof useGetScheduledWorkflows>);
};

describe("ScheduledFlowsPage", () => {
  afterEach(async () => {
    await cleanup();
    vi.resetAllMocks();
  });

  test("shows a loading indicator before the first response", async () => {
    // GIVEN
    respondWith({ data: undefined });

    // WHEN
    const component = await render(<ScheduledFlowsPage />);

    // THEN
    await expect.element(component.getByText("Loading...").first()).toBeVisible();
    await expect.element(component.getByRole("table")).not.toBeInTheDocument();
  });

  test("says the flows could not be loaded and offers to try again when no data was loaded", async () => {
    // GIVEN
    respondWith({ data: undefined, error: new Error("task manager unreachable") });

    // WHEN
    const component = await render(<ScheduledFlowsPage />);

    // THEN
    await expect
      .element(component.getByText("The scheduled flows could not be loaded."))
      .toBeVisible();
    await expect.element(component.getByText("task manager unreachable")).toBeVisible();
    await expect.element(component.getByRole("button", { name: "Try again" })).toBeVisible();
  });

  test("keeps the loaded rows and offers a retry when a refresh fails", async () => {
    // GIVEN
    respondWith({ data: [workflow], error: new Error("refresh failed"), isRefetchError: true });

    // WHEN
    const component = await render(<ScheduledFlowsPage />);

    // THEN
    await expect.element(component.getByText("clean-up-deadlocks")).toBeVisible();
    await expect
      .element(component.getByText("The scheduled flows could not be refreshed."))
      .toBeVisible();
    await expect.element(component.getByRole("button", { name: "Retry" })).toBeVisible();
    await expect
      .element(component.getByText("The scheduled flows could not be loaded."))
      .not.toBeInTheDocument();
  });

  test("says what to check when the task manager has no scheduled flow", async () => {
    // GIVEN
    respondWith({ data: [] });

    // WHEN
    const component = await render(<ScheduledFlowsPage />);

    // THEN
    await expect.element(component.getByText("No scheduled flows")).toBeVisible();
    await expect
      .element(component.getByText(/check that at least one task worker is running/))
      .toBeVisible();
    await expect.element(component.getByRole("table")).not.toBeInTheDocument();
  });

  test("names the length of the summary window in the description", async () => {
    // GIVEN
    respondWith({ data: [workflow] });

    // WHEN
    const component = await render(<ScheduledFlowsPage />);

    // THEN
    await expect
      .element(
        component.getByText(
          "Background flows that Infrahub runs on a schedule, with their runs of the last 24 hours"
        )
      )
      .toBeVisible();
  });
});
