import { afterEach, describe, expect, test, vi } from "vitest";
import { page } from "vitest/browser";

import { BranchStatus } from "@/shared/api/graphql/generated/types";

import { AuthContext } from "@/entities/authentication/ui/auth-provider";
import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { BranchSelector } from "@/entities/branches/ui/branch-selector";
import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import { useGetBranchesPaginated } from "@/entities/branches/ui/queries/get-branches.query";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";

vi.mock("@/entities/branches/ui/queries/get-branches.query");

const DEFAULT_VIEWPORT = { width: 1280, height: 720 };

const mockBranches = (branches: Array<BranchListItem>, { isFetchingNextPage = false } = {}) => {
  vi.mocked(useGetBranchesPaginated, { partial: true }).mockReturnValue({
    data: { pages: [branches], pageParams: [0] },
    fetchNextPage: vi.fn(),
    isFetchingNextPage,
    isPending: false,
  });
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
  afterEach(async () => {
    vi.resetAllMocks();
    document.documentElement.style.removeProperty("font-size");
    await page.viewport(DEFAULT_VIEWPORT.width, DEFAULT_VIEWPORT.height);
  });

  test.each([16, 20])(
    "keeps each status badge inside its own row at a root font size of %i px",
    async (rootFontSize) => {
      // GIVEN
      document.documentElement.style.fontSize = `${rootFontSize}px`;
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
    }
  );

  test("keeps the loading row above the row that creates a branch at a root font size of 20 px", async () => {
    // GIVEN
    document.documentElement.style.fontSize = "20px";
    mockBranches(branchesToRebase, { isFetchingNextPage: true });
    await render(
      <AuthContext
        value={{ accessToken: "token", isAuthenticated: true, setToken: () => {}, user: null }}
      >
        <BranchSelector />
      </AuthContext>
    );
    await page.getByTestId("branch-selector-trigger").click();

    // WHEN
    await page.getByRole("searchbox").fill("branch");

    // THEN
    const loadingRow = page.getByRole("option", { name: "loading..." });
    const createRow = page.getByRole("option", { name: "Create branch" });
    await expect
      .poll(
        () =>
          createRow.element().getBoundingClientRect().top -
          loadingRow.element().getBoundingClientRect().bottom
      )
      .toBeGreaterThanOrEqual(0);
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

  test("keeps the list of branches inside a window narrower than the list", async () => {
    // GIVEN
    mockBranches(branchesToRebase);
    await page.viewport(375, DEFAULT_VIEWPORT.height);
    await render(<BranchSelector />);

    // WHEN
    await page.getByTestId("branch-selector-trigger").click();

    // THEN
    const list = page.getByRole("dialog");
    await expect.element(list).toBeVisible();
    const { left, right } = list.element().getBoundingClientRect();
    expect(left).toBeGreaterThanOrEqual(0);
    expect(right).toBeLessThanOrEqual(window.innerWidth);
  });

  test("shows the whole name and status of a current branch that needs a rebase", async () => {
    // GIVEN
    const currentBranch = generateBranch({
      name: "feature/new-site-paris",
      status: BranchStatus.NEED_UPGRADE_REBASE,
    });

    // WHEN
    const component = await render(
      <CurrentBranchProvider value={{ currentBranch, setCurrentBranch: () => {} }}>
        <BranchSelector />
      </CurrentBranchProvider>
    );

    // THEN
    await expect.element(component.getByText("Rebase needed (upgrade)")).toBeVisible();
    const name = component.getByText("feature/new-site-paris").element();
    expect(name.scrollWidth).toBeLessThanOrEqual(name.clientWidth);
  });
});
