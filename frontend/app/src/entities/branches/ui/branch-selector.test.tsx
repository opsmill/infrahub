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

describe("BranchSelector", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("keeps the status badges of long branch names apart", async () => {
    // GIVEN
    mockBranches(
      ["first", "second"].map((prefix) =>
        generateBranch({
          id: prefix,
          name: `${prefix}-branch-with-a-name-longer-than-the-selector`,
          status: BranchStatus.NEED_UPGRADE_REBASE,
          sync_with_git: true,
        })
      )
    );
    await render(<BranchSelector />);

    // WHEN
    await page.getByTestId("branch-selector-trigger").click();

    // THEN
    const badges = page.getByText("Rebase needed (upgrade)");
    await expect.element(badges.nth(1)).toBeVisible();
    const [first, second] = badges.elements().map((badge) => badge.getBoundingClientRect());
    expect(first?.bottom).toBeLessThan(second?.top ?? 0);
  });
});
