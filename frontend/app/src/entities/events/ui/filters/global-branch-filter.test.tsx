import { TagGroup, TagList } from "react-aria-components";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { store } from "@/shared/stores";

import { branchesState } from "@/entities/branches/stores";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";

import { render } from "../../../../../tests/components/render";
import { generateBranch } from "../../../../../tests/fake/branch";
import { GlobalBranchFilter } from "./global-branch-filter";

vi.mock("@/entities/branches/ui/branches-provider");
vi.mock("@/entities/nodes/filters/ui/hooks/use-filters");

const renderInTagGroup = () =>
  render(
    <TagGroup aria-label="Filter group">
      <TagList>
        <GlobalBranchFilter />
      </TagList>
    </TagGroup>
  );

describe("GlobalBranchFilter", () => {
  const useCurrentBranchMock = vi.mocked(useCurrentBranch);
  const useFiltersMock = vi.mocked(useFilters);

  beforeEach(() => {
    store.set(branchesState, []);
    store.set(deletingBranchIdsState, []);
  });

  afterEach(() => {
    vi.resetAllMocks();
  });

  test("does not filter by branch when the current branch is the default branch, whatever its name", async () => {
    // GIVEN
    const setFilters = vi.fn<(filters: Array<Filter>) => void>();
    useFiltersMock.mockReturnValue([[], setFilters]);
    useCurrentBranchMock.mockReturnValue({
      currentBranch: generateBranch({ name: "primary", is_default: true }),
      setCurrentBranch: () => {},
    });

    // WHEN
    const component = await renderInTagGroup();

    // THEN
    await expect.element(component.getByText("Branch", { exact: true })).toBeVisible();
    expect(setFilters).not.toHaveBeenCalled();
  });

  test("filters by the current branch when it is not the default branch, even if it is named main", async () => {
    // GIVEN
    const setFilters = vi.fn<(filters: Array<Filter>) => void>();
    useFiltersMock.mockReturnValue([[], setFilters]);
    useCurrentBranchMock.mockReturnValue({
      currentBranch: generateBranch({ name: "main", is_default: false }),
      setCurrentBranch: () => {},
    });

    // WHEN
    const component = await renderInTagGroup();

    // THEN
    await expect.element(component.getByText("Branch", { exact: true })).toBeVisible();
    expect(setFilters).toHaveBeenCalledWith([{ name: "branches__value", value: "main" }]);
  });

  test("does not offer a branch that is being deleted", async () => {
    // GIVEN
    store.set(branchesState, [
      generateBranch({ id: "id-1", name: "feature-1" }),
      generateBranch({ id: "id-2", name: "feature-2" }),
    ]);
    store.set(deletingBranchIdsState, ["id-1"]);
    useFiltersMock.mockReturnValue([[], vi.fn()]);
    useCurrentBranchMock.mockReturnValue({
      currentBranch: generateBranch({ name: "main", is_default: true }),
      setCurrentBranch: () => {},
    });
    const component = await renderInTagGroup();

    // WHEN
    await component.getByText("Branch", { exact: true }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "feature-2" })).toBeVisible();
    await expect
      .element(component.getByRole("option", { name: "feature-1" }))
      .not.toBeInTheDocument();
  });
});
