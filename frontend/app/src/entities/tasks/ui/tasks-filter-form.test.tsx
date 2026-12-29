import { afterEach, describe, expect, test } from "vitest";

import { store } from "@/shared/stores";

import { branchesState } from "@/entities/branches/stores";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";
import { TasksFilterForm } from "@/entities/tasks/ui/tasks-filter-form";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";

describe("TasksFilterForm", () => {
  afterEach(() => {
    store.set(branchesState, []);
    store.set(deletingBranchIdsState, []);
  });

  test("does not offer a branch that is being deleted", async () => {
    // GIVEN
    store.set(branchesState, [
      generateBranch({ id: "id-1", name: "feature-1" }),
      generateBranch({ id: "id-2", name: "feature-2" }),
    ]);
    store.set(deletingBranchIdsState, ["id-1"]);
    const component = await render(<TasksFilterForm filters={[]} />);

    // WHEN
    await component.getByLabelText("Branch").click();

    // THEN
    await expect.element(component.getByRole("option", { name: "feature-2" })).toBeVisible();
    await expect
      .element(component.getByRole("option", { name: "feature-1" }))
      .not.toBeInTheDocument();
  });
});
