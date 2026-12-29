import { beforeEach, describe, expect, test, vi } from "vitest";

import { store } from "@/shared/stores";

import { branchesState } from "@/entities/branches/stores";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";
import { ProposedChangeCreateForm } from "@/entities/proposed-changes/ui/create-form";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";

vi.mock("@/entities/schema/ui/hooks/useSchema");
vi.mock("@/shared/components/editor/markdown", () => ({ MarkdownEditor: () => null }));
vi.mock("@/shared/components/inputs/relationship-many", () => ({
  RelationshipManyInput: () => null,
}));

describe("ProposedChangeCreateForm", () => {
  beforeEach(() => {
    store.set(branchesState, []);
    store.set(deletingBranchIdsState, []);
    vi.mocked(useSchema).mockReturnValue({ schema: { relationships: [] } } as unknown as ReturnType<
      typeof useSchema
    >);
  });

  test("does not offer a source branch that is being deleted", async () => {
    // GIVEN
    store.set(branchesState, [
      generateBranch({ id: "main", name: "main", is_default: true }),
      generateBranch({ id: "id-1", name: "feature-1" }),
      generateBranch({ id: "id-2", name: "feature-2" }),
    ]);
    store.set(deletingBranchIdsState, ["id-1"]);
    const component = await render(<ProposedChangeCreateForm />);

    // WHEN
    await component.getByLabelText("Source Branch *").click();

    // THEN
    await expect.element(component.getByRole("option", { name: "feature-2" })).toBeVisible();
    await expect
      .element(component.getByRole("option", { name: "feature-1" }))
      .not.toBeInTheDocument();
  });
});
