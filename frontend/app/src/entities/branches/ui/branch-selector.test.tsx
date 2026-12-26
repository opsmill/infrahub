import { afterEach, describe, expect, test, vi } from "vitest";
import { page } from "vitest/browser";

import { BranchStatus } from "@/shared/api/graphql/generated/types";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { BranchSelector } from "@/entities/branches/ui/branch-selector";
import { useGetBranchesPaginated } from "@/entities/branches/ui/queries/get-branches.query";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";

vi.mock("@/entities/branches/ui/queries/get-branches.query");

const mockBranches = (branches: Array<BranchListItem>) => {
  vi.mocked(useGetBranchesPaginated).mockReturnValue({
    data: { pages: [branches] },
    fetchNextPage: vi.fn(),
    isFetchingNextPage: false,
    isPending: false,
  } as unknown as ReturnType<typeof useGetBranchesPaginated>);
};

const branchesToRebase = ["first", "second"].map((prefix) =>
  generateBranch({
    id: prefix,
    name: `${prefix}-branch-with-a-name-longer-than-the-selector`,
    status: BranchStatus.NEED_UPGRADE_REBASE,
    sync_with_git: true,
  })
);

describe("BranchSelector", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("keeps each status badge inside its own row", async () => {
    // GIVEN
    mockBranches(branchesToRebase);
    await render(<BranchSelector />);

    // WHEN
    await page.getByTestId("branch-selector-trigger").click();

    // THEN
    const firstRow = page.getByRole("option", { name: "first-branch" });
    const secondRow = page.getByRole("option", { name: "second-branch" });
    await expect
      .poll(
        () =>
          secondRow.element().getBoundingClientRect().top -
          firstRow.element().getBoundingClientRect().bottom
      )
      .toBeGreaterThanOrEqual(0);
    const badge = firstRow.getByText("Rebase needed (upgrade)");
    expect(badge.element().getBoundingClientRect().height).toBeLessThan(
      firstRow.element().getBoundingClientRect().height
    );
  });

  test("gives a long branch name more room than its status badge", async () => {
    // GIVEN
    mockBranches(branchesToRebase);
    await render(<BranchSelector />);

    // WHEN
    await page.getByTestId("branch-selector-trigger").click();

    // THEN
    const row = page.getByRole("option", { name: "first-branch" });
    const name = row.getByTitle("first-branch");
    const badge = row.getByText("Rebase needed (upgrade)");
    await expect.element(badge).toBeVisible();
    expect(name.element().getBoundingClientRect().width).toBeGreaterThan(
      badge.element().getBoundingClientRect().width
    );
  });
});
