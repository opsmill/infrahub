import { expect, test, vi } from "vitest";

import { store } from "@/shared/stores";

import { fetchAllBranches } from "@/entities/branches/domain/use-cases/get-branches";
import { branchesState } from "@/entities/branches/stores";
import { getTaskDetails } from "@/entities/tasks/domain/use-cases/get-task-details";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";
import { generateTaskListRow } from "../../../../tests/fake/task";
import { TaskItemDetails } from "./task-item-details";

vi.mock("@/entities/branches/domain/use-cases/get-branches");
vi.mock("@/entities/tasks/domain/use-cases/get-task-details");
vi.mock("@/entities/nodes/object/ui/queries/get-display-label.query", () => ({
  useNodeLabel: () => ({ data: { id: "check-1", __typename: "CoreCheckDefinition" } }),
}));

const renderTask = (workflow: string) => {
  vi.mocked(getTaskDetails).mockResolvedValue([
    {
      ...generateTaskListRow({
        workflow,
        branch: "task-branch",
        related_nodes: [{ id: "check-1", kind: "CoreCheckDefinition" }],
      }),
      created_at: "2026-12-04T11:00:00+00:00",
      related_node: null,
      logs: { edges: [] },
    },
  ]);
  return render(<TaskItemDetails />);
};

test("a manual check task links to the definition and latest instances on the task branch", async () => {
  const component = await renderTask("request-check-definition-run");
  await expect
    .element(component.getByRole("link", { name: "check-1" }))
    .toHaveAttribute("href", "/objects/CoreCheckDefinition/check-1?branch=task-branch");
  await expect
    .element(component.getByRole("link", { name: "View latest instances" }))
    .toHaveAttribute("href", "/objects/CoreCheckDefinition/check-1/instances?branch=task-branch");
  await expect.element(component.getByText("COMPLETED")).toBeVisible();
});

test("other workflows keep their related node without an instances link", async () => {
  const component = await renderTask("request-generator-definition-run");
  await expect.element(component.getByRole("link", { name: "check-1" })).toBeVisible();
  expect(component.getByRole("link", { name: "View latest instances" }).query()).toBeNull();
});

test("opens latest instances on the working branch after confirming deletion of the task branch", async () => {
  const initialUrl = window.location.href;
  const initialBranches = store.get(branchesState);
  const work = generateBranch({ name: "work" });
  try {
    window.history.replaceState(null, "", "/tasks/log?branch=work&at=2025-01-02T03:04:00.000Z");
    store.set(branchesState, [work]);
    vi.mocked(fetchAllBranches).mockResolvedValue([work]);
    const component = await renderTask("request-check-definition-run");

    await expect
      .element(component.getByRole("link", { name: "check-1" }))
      .toHaveAttribute(
        "href",
        "/objects/CoreCheckDefinition/check-1?branch=work&at=2025-01-02T03%3A04%3A00.000Z"
      );
    await expect
      .element(component.getByRole("link", { name: "View latest instances" }))
      .toHaveAttribute("href", "/objects/CoreCheckDefinition/check-1/instances?branch=work");
  } finally {
    vi.mocked(fetchAllBranches).mockReset();
    store.set(branchesState, initialBranches);
    window.history.replaceState(null, "", initialUrl);
  }
});
