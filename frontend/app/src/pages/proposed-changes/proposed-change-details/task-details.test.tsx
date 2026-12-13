import { Route, Routes } from "react-router";
import { afterEach, describe, expect, test, vi } from "vitest";

import { getTaskDetailsTitleFromApi } from "@/entities/tasks/api/get-task-details-title-from-api";

import { render } from "../../../../tests/components/render";
import { Component as ProposedChangeDetailsPage } from "../details";
import { Component as ProposedChangeTaskDetailsPage } from "./task-details";

vi.mock("@/entities/tasks/api/get-task-details-title-from-api");
vi.mock("@/entities/schema/ui/hooks/useSchema", () => ({
  useSchema: () => ({ schema: {} }),
}));
vi.mock("@/entities/proposed-changes/ui/queries/get-proposed-change-details.query", () => {
  const data = {
    proposedChangeData: {
      id: "pc-1",
      __typename: "CoreProposedChange",
      source_branch: { value: "feature" },
      destination_branch: { value: "main" },
    },
  };
  return { useGetProposedChangeDetails: () => ({ data }) };
});
vi.mock("@/entities/proposed-changes/ui/tabs/proposed-change-tabs", () => ({
  ProposedChangeTabs: () => null,
}));
vi.mock("@/shared/components/buttons/retry", () => ({
  Retry: ({ onClick }: { onClick: () => void }) => <button onClick={onClick}>Refresh</button>,
}));
vi.mock("@/entities/tasks/ui/task-item-details", () => ({
  TaskItemDetails: () => <p>Logs of the task</p>,
}));

const initialPath = window.location.pathname;

const renderPage = () => {
  window.history.replaceState(null, "", "/proposed-changes/pc-1/tasks/task-1");

  return render(
    <Routes>
      <Route path="/proposed-changes/:proposedChangeId" element={<ProposedChangeDetailsPage />}>
        <Route path="tasks/:taskId" element={<ProposedChangeTaskDetailsPage />} />
      </Route>
    </Routes>
  );
};

describe("ProposedChangeTaskDetailsPage", () => {
  afterEach(() => {
    window.history.replaceState(null, "", initialPath);
  });

  test("refreshes the Retry action with the proposed change", async () => {
    // GIVEN
    const taskResponse = (available: boolean) =>
      ({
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
                    {
                      action: "RETRY",
                      available,
                      unavailability_reason: available ? null : "The artifact checks passed.",
                    },
                  ],
                },
              },
            ],
          },
        },
      }) as Awaited<ReturnType<typeof getTaskDetailsTitleFromApi>>;
    vi.mocked(getTaskDetailsTitleFromApi).mockResolvedValue(taskResponse(true));

    // WHEN
    const component = await renderPage();

    // THEN
    const retry = component.getByRole("button", { name: "Retry" });
    await expect.element(retry).toBeEnabled();
    await expect
      .element(component.getByRole("link", { name: "All tasks" }))
      .toHaveAttribute("href", "/proposed-changes/pc-1/tasks");
    await expect.element(component.getByText("Logs of the task")).toBeVisible();
    expect(getTaskDetailsTitleFromApi).toHaveBeenCalledWith({ ids: ["task-1"] });

    // WHEN the checks pass and the user refreshes the proposed change
    vi.mocked(getTaskDetailsTitleFromApi).mockResolvedValue(taskResponse(false));
    await component.getByRole("button", { name: "Refresh" }).click();

    // THEN
    await expect.element(retry).toBeDisabled();
  });
});
