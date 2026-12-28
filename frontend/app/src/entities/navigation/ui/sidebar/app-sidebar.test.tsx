import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ReactAriaRouterProvider } from "@/app/providers/react-aria-router-provider";

import { BranchesProvider, useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getAllBranchesQueryOptions } from "@/entities/branches/ui/queries/get-branches.query";
import { menuQueryOptions } from "@/entities/navigation/ui/queries/get-menu.query";
import { AppSidebar } from "@/entities/navigation/ui/sidebar/app-sidebar";

import { render } from "../../../../../tests/components/render";
import { generateBranch } from "../../../../../tests/fake/branch";
import { generateMenuItem } from "../../../../../tests/fake/menu";

vi.mock("@/entities/search/ui/search-anywhere/search-anywhere", () => ({
  SearchAnywhere: () => null,
}));
vi.mock("@/entities/user-profile/ui/account-menu", () => ({ AccountMenu: () => null }));

const primary = generateBranch({ name: "primary", is_default: true });
const feature = generateBranch({ id: "feature", name: "feature" });

function BranchSwitcher() {
  const { currentBranch, setCurrentBranch } = useCurrentBranch();
  const next = currentBranch.is_default ? feature : primary;

  return (
    <button type="button" onClick={() => setCurrentBranch(next)}>
      Switch to {next.name}
    </button>
  );
}

function renderSidebar() {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  client.setQueryData(getAllBranchesQueryOptions().queryKey, [primary, feature]);
  for (const branch of [primary, feature]) {
    const { queryKey } = menuQueryOptions({ branchName: branch.name, atDate: null });
    client.setQueryData(queryKey, {
      sections: {
        object: [generateMenuItem({ label: "Locations" })],
        internal: [
          generateMenuItem({ label: "Proposed Changes", path: "/proposed-changes" }),
          generateMenuItem({
            label: "Actions",
            children: [
              generateMenuItem({
                label: "Generator Definitions",
                path: "/objects/CoreGeneratorDefinition",
              }),
            ],
          }),
        ],
      },
    });
  }

  return render(
    <QueryClientProvider client={client}>
      <ReactAriaRouterProvider>
        <BranchesProvider>
          <BranchSwitcher />
          <AppSidebar />
        </BranchesProvider>
      </ReactAriaRouterProvider>
    </QueryClientProvider>
  );
}

describe("AppSidebar with cached branch menus", () => {
  const initialUrl = window.location.href;

  afterEach(() => {
    localStorage.removeItem("sidebar_state");
    window.history.replaceState({}, "", initialUrl);
  });

  test.each(["expanded", "collapsed"])(
    "updates %s links before following them on a previously visited branch",
    async (state) => {
      // GIVEN
      localStorage.setItem("sidebar_state", state);
      window.history.replaceState({}, "", "/");
      const sidebar = await renderSidebar();
      await sidebar.getByRole("button", { name: "Switch to feature" }).click();
      await expect.poll(() => window.location.search).toBe("?branch=feature");
      await sidebar.getByRole("button", { name: "Switch to primary" }).click();
      await expect.poll(() => window.location.search).toBe("");

      // WHEN
      await sidebar.getByRole("button", { name: "Switch to feature" }).click();

      // THEN
      await expect
        .element(sidebar.getByRole("link", { name: "Infrahub home" }))
        .toHaveAttribute("href", "/?branch=feature");
      await expect
        .element(sidebar.getByRole("link", { name: "Locations" }))
        .toHaveAttribute("href", "/objects/Locations?branch=feature");
      const proposedChanges = sidebar.getByRole("link", { name: "Proposed Changes" });
      await expect
        .element(proposedChanges)
        .toHaveAttribute("href", "/proposed-changes?branch=feature");
      await proposedChanges.click();
      await expect
        .poll(() => window.location.pathname + window.location.search)
        .toBe("/proposed-changes?branch=feature");
      await sidebar.getByRole("button", { name: "Actions" }).click();
      await sidebar.getByRole("menuitem", { name: "Generator Definitions" }).click();
      await expect
        .poll(() => window.location.pathname + window.location.search)
        .toBe("/objects/CoreGeneratorDefinition?branch=feature");
    }
  );

  test("removes the previous branch from every link on returning to the default branch", async () => {
    // GIVEN
    window.history.replaceState({}, "", "/?branch=feature");
    const sidebar = await renderSidebar();

    // WHEN
    await sidebar.getByRole("button", { name: "Switch to primary" }).click();

    // THEN
    await expect
      .element(sidebar.getByRole("link", { name: "Infrahub home" }))
      .toHaveAttribute("href", "/");
    await expect
      .element(sidebar.getByRole("link", { name: "Locations" }))
      .toHaveAttribute("href", "/objects/Locations");
    await expect
      .element(sidebar.getByRole("link", { name: "Proposed Changes" }))
      .toHaveAttribute("href", "/proposed-changes");
  });
});
