import { afterEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import type { ScheduledWorkflow } from "@/entities/tasks/domain/model/scheduled-workflow";
import { useGetScheduledWorkflows } from "@/entities/tasks/ui/queries/get-scheduled-workflows.query";

import { render } from "../../../tests/components/render";
import { generateScheduledWorkflow } from "../../../tests/fake/scheduled-workflow";
import { Component as ScheduledFlowsPage } from "./scheduled";

vi.mock("@/entities/tasks/ui/queries/get-scheduled-workflows.query", async (importOriginal) => ({
  ...(await importOriginal()),
  useGetScheduledWorkflows: vi.fn(),
}));

const workflow = generateScheduledWorkflow({ latestRun: null });

const respondWith = ({
  data,
  error = null,
  isRefetchError = false,
  isRefetching = false,
}: {
  data: ScheduledWorkflow[] | undefined;
  error?: Error | null;
  isRefetchError?: boolean;
  isRefetching?: boolean;
}) => {
  vi.mocked(useGetScheduledWorkflows).mockReturnValue({
    data,
    error,
    isRefetchError,
    isRefetching,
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
    await expect.element(component.getByRole("alert")).toBeVisible();
    await expect.element(component.getByRole("button", { name: "Try again" })).toBeVisible();
  });

  test("keeps the error and marks the button pending while a retry of the first load runs", async () => {
    // GIVEN
    respondWith({
      data: undefined,
      error: new Error("task manager unreachable"),
      isRefetching: true,
    });

    // WHEN
    const component = await render(<ScheduledFlowsPage />);

    // THEN
    await expect
      .element(component.getByText("The scheduled flows could not be loaded."))
      .toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Try again" }))
      .toHaveAttribute("aria-disabled", "true");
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

  test("says to restart the API server when the task manager has no scheduled flow", async () => {
    // GIVEN
    respondWith({ data: [] });

    // WHEN
    const component = await render(<ScheduledFlowsPage />);

    // THEN
    await expect.element(component.getByText("No scheduled flows")).toBeVisible();
    await expect
      .element(component.getByText(/restart the API server to create them/))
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
