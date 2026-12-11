import { Outlet, Route, Routes } from "react-router";
import { afterEach, describe, expect, test, vi } from "vitest";

import { getTaskDetailsTitleFromApi } from "@/entities/tasks/api/get-task-details-title-from-api";

import { render } from "../../../../tests/components/render";
import { Component as ProposedChangeTaskDetailsPage } from "./task-details";

vi.mock("@/entities/tasks/api/get-task-details-title-from-api");
vi.mock("@/entities/tasks/ui/task-item-details", () => ({
  TaskItemDetails: () => <p>Logs of the task</p>,
}));

const initialPath = window.location.pathname;

const renderPage = () => {
  window.history.replaceState(null, "", "/proposed-changes/pc-1/tasks/task-1");

  return render(
    <Routes>
      <Route
        path="/proposed-changes/:proposedChangeId"
        element={<Outlet context={{ proposedChangeData: { id: "pc-1" } }} />}
      >
        <Route path="tasks/:taskId" element={<ProposedChangeTaskDetailsPage />} />
      </Route>
    </Routes>
  );
};

describe("ProposedChangeTaskDetailsPage", () => {
  afterEach(() => {
    window.history.replaceState(null, "", initialPath);
  });

  test("shows the Retry action of an artifact check task", async () => {
    // GIVEN
    vi.mocked(getTaskDetailsTitleFromApi).mockResolvedValue({
      data: {
        InfrahubTask: {
          count: 1,
          edges: [
            {
              node: {
                id: "task-1",
                title: "Validating generation of artifacts for startup-config",
                state: "COMPLETED",
                workflow: "artifacts-generation-validation",
                available_actions: [
                  { action: "RETRY", available: true, unavailability_reason: null },
                ],
              },
            },
          ],
        },
      },
    } as Awaited<ReturnType<typeof getTaskDetailsTitleFromApi>>);

    // WHEN
    const component = await renderPage();

    // THEN
    await expect.element(component.getByRole("button", { name: "Retry" })).toBeVisible();
    await expect
      .element(component.getByRole("link", { name: "All tasks" }))
      .toHaveAttribute("href", "/proposed-changes/pc-1/tasks");
    await expect.element(component.getByText("Logs of the task")).toBeVisible();
    expect(getTaskDetailsTitleFromApi).toHaveBeenCalledWith({ ids: ["task-1"] });
  });
});
