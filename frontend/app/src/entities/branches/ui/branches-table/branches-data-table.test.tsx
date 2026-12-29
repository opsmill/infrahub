import { beforeEach, describe, expect, test, vi } from "vitest";

import { COLUMN_MAX_WIDTH, WIDE_COLUMN_MAX_WIDTH } from "@/shared/components/table/style";
import { store } from "@/shared/stores";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { toBranchTableRows } from "@/entities/branches/ui/branches-table/branch-table-row";
import { BranchesDataTable } from "@/entities/branches/ui/branches-table/branches-data-table";
import { getBranchTableColumns } from "@/entities/branches/ui/branches-table/get-branch-table-columns";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { useGetProposedChanges } from "@/entities/proposed-changes/ui/queries/get-proposed-changes.query";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { render } from "../../../../../tests/components/render";
import { generateBranch } from "../../../../../tests/fake/branch";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/proposed-changes/ui/queries/get-proposed-changes.query");
vi.mock("@/entities/schema/ui/hooks/useSchema");
vi.mock("@/entities/nodes/object/ui/queries/get-objects-count.query");

const main = generateBranch({ id: "branch-main", name: "main", is_default: true });
const feature = generateBranch({ id: "branch-feature", name: "feature", sync_with_git: false });

const FIT = `fit-content(${COLUMN_MAX_WIDTH})`;

describe("BranchesDataTable", () => {
  beforeEach(() => {
    vi.mocked(useAuth).mockReturnValue({
      accessToken: "token",
      isAuthenticated: true,
      setToken: vi.fn(),
      user: null,
    } as unknown as ReturnType<typeof useAuth>);
    vi.mocked(useSchema).mockReturnValue({ schema: null } as unknown as ReturnType<
      typeof useSchema
    >);
    vi.mocked(useGetProposedChanges).mockReturnValue({
      data: undefined,
      isPending: false,
    } as unknown as ReturnType<typeof useGetProposedChanges>);
    vi.mocked(useObjectsCount).mockReturnValue({
      data: 0,
      isLoading: false,
    } as unknown as ReturnType<typeof useObjectsCount>);
  });

  test("ticking a row selects it and offers to delete that branch", async () => {
    // GIVEN
    const component = await render(
      <BranchesDataTable
        columns={getBranchTableColumns()}
        data={toBranchTableRows([main, feature], {})}
      />
    );

    // WHEN
    await component.getByRole("checkbox", { name: "Select feature" }).click({ force: true });
    await component.getByRole("button", { name: "Delete" }).click();

    // THEN
    await expect.element(component.getByRole("toolbar")).toMatchTextContent("1 selected");
    await expect.element(component.getByRole("dialog")).toMatchTextContent("`feature`");
  });

  test("sizes each column by its own track, whatever its position", async () => {
    // GIVEN
    const columns = getBranchTableColumns();

    // WHEN
    const inOrder = await render(
      <BranchesDataTable columns={columns} data={[]} data-testid="in-order" />
    );
    const reversed = await render(
      <BranchesDataTable columns={[...columns].reverse()} data={[]} data-testid="reversed" />
    );

    // THEN
    const tracks = [
      `fit-content(${WIDE_COLUMN_MAX_WIDTH})`,
      FIT,
      "minmax(150px, 200px)",
      "minmax(12rem, 18rem)",
      "9rem",
      FIT,
      FIT,
      FIT,
      FIT,
      "2.5rem",
    ];
    const templateOf = (element: Element) =>
      element instanceof HTMLElement ? element.style.gridTemplateColumns : null;
    expect(templateOf(inOrder.getByTestId("in-order").element())).toBe(tracks.join(" "));
    expect(templateOf(reversed.getByTestId("reversed").element())).toBe(
      [...tracks].reverse().join(" ")
    );
  });

  test("keeps the active branch after the toolbar reports a failed deletion", async () => {
    const initialUrl = window.location.href;
    try {
      window.history.replaceState(null, "", "/branches?branch=feature");
      vi.stubGlobal("fetch", async () => Response.json({ data: { BranchDelete: { ok: false } } }));
      const component = await render(
        <BranchesDataTable
          columns={getBranchTableColumns()}
          data={toBranchTableRows([main, feature], {})}
        />
      );
      await component.getByRole("checkbox", { name: "Select feature" }).click({ force: true });
      await component.getByRole("toolbar").getByRole("button", { name: "Delete" }).click();
      await component.getByTestId("modal-delete-confirm").click();

      await expect.element(component.getByText("Failed to delete branch: feature")).toBeVisible();
      expect(window.location.search).toBe("?branch=feature");
    } finally {
      vi.unstubAllGlobals();
      window.history.replaceState(null, "", initialUrl);
    }
  });

  test("reports the failed branch and its reason once after a partial deletion", async () => {
    const initialUrl = window.location.href;
    const initialDeleting = store.get(deletingBranchIdsState);
    try {
      window.history.replaceState(null, "", "/branches?branch=feature");
      vi.stubGlobal(
        "fetch",
        vi
          .fn()
          .mockResolvedValueOnce(Response.json({ errors: [{ message: "Merge in progress" }] }))
          .mockResolvedValueOnce(Response.json({ data: { BranchDelete: { ok: true } } }))
      );
      const component = await render(
        <BranchesDataTable
          columns={getBranchTableColumns()}
          data={toBranchTableRows(
            [main, feature, generateBranch({ name: "other", sync_with_git: false })],
            {}
          )}
        />
      );
      await component.getByRole("checkbox", { name: "Select feature" }).click({ force: true });
      await component.getByRole("checkbox", { name: "Select other" }).click({ force: true });
      await component.getByRole("toolbar").getByRole("button", { name: "Delete" }).click();
      await component.getByTestId("modal-delete-confirm").click();

      await expect
        .element(component.getByText("Failed to delete branch: feature. Merge in progress"))
        .toBeVisible();
      expect(component.getByText(/Failed to delete branch/).elements()).toHaveLength(1);
      await expect.element(component.getByText(/Deletion of branch other started/)).toBeVisible();
      expect(document.querySelectorAll(".Toastify__toast")).toHaveLength(2);
      expect(window.location.search).toBe("?branch=feature");
    } finally {
      store.set(deletingBranchIdsState, initialDeleting);
      vi.unstubAllGlobals();
      window.history.replaceState(null, "", initialUrl);
    }
  });
});
