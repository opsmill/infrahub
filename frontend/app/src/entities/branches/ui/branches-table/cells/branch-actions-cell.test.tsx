import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { BranchActionsCell } from "@/entities/branches/ui/branches-table/cells/branch-actions-cell";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";

import { render } from "../../../../../../tests/components/render";
import { generateBranch } from "../../../../../../tests/fake/branch";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/nodes/object/ui/queries/get-objects-count.query");

const initialUrl = window.location.pathname + window.location.search;
const currentUrl = () => window.location.pathname + window.location.search;

describe("BranchActionsCell", () => {
  beforeEach(() => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.mocked(useAuth).mockReturnValue({ isAuthenticated: true } as ReturnType<typeof useAuth>);
    vi.mocked(useObjectsCount).mockReturnValue({
      data: 0,
      isLoading: false,
    } as unknown as ReturnType<typeof useObjectsCount>);
    window.history.replaceState(null, "", "/branches?branch=feature");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    window.history.replaceState(null, "", initialUrl);
  });

  test("shows the reason and keeps the branch selected when the server refuses the deletion", async () => {
    // GIVEN
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          data: { BranchDelete: null },
          errors: [
            {
              message: "You are not allowed to delete a branch you did not create",
              path: ["BranchDelete"],
              extensions: { code: "PERMISSION_DENIED", http_status: 403, data: {} },
            },
          ],
        })
      )
    );
    const component = await render(
      <BranchActionsCell branch={generateBranch({ name: "feature" })} />
    );
    await component.getByTestId("branch-actions-cell-feature").click();
    await component.getByRole("menuitem", { name: "Delete" }).click();

    // WHEN
    await component.getByRole("dialog").getByRole("button", { name: "Delete" }).click();

    // THEN
    await expect
      .element(component.getByText("You are not allowed to delete a branch you did not create"))
      .toBeVisible();
    expect(currentUrl()).toBe("/branches?branch=feature");
  });

  test("clears the selected branch once the server accepts the deletion", async () => {
    // GIVEN
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ data: { BranchDelete: { ok: true, task: null } } }))
    );
    const component = await render(
      <BranchActionsCell branch={generateBranch({ name: "feature" })} />
    );
    await component.getByTestId("branch-actions-cell-feature").click();
    await component.getByRole("menuitem", { name: "Delete" }).click();

    // WHEN
    await component.getByRole("dialog").getByRole("button", { name: "Delete" }).click();

    // THEN
    await expect.poll(currentUrl).toBe("/branches");
  });
});
