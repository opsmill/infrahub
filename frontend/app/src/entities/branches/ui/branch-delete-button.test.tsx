import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { BranchDeleteButton } from "@/entities/branches/ui/branch-delete-button";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";

vi.mock("@/entities/authentication/ui/auth-provider");
vi.mock("@/entities/nodes/object/ui/queries/get-objects-count.query");

const initialUrl = window.location.pathname + window.location.search;
const currentUrl = () => window.location.pathname + window.location.search;

const respondToDelete = (body: unknown) =>
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => Response.json(body))
  );

describe("BranchDeleteButton", () => {
  beforeEach(() => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.mocked(useAuth).mockReturnValue({ isAuthenticated: true } as ReturnType<typeof useAuth>);
    vi.mocked(useObjectsCount).mockReturnValue({
      data: 0,
      isLoading: false,
    } as unknown as ReturnType<typeof useObjectsCount>);
    window.history.replaceState(null, "", "/branches/feature?branch=feature");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    window.history.replaceState(null, "", initialUrl);
  });

  test("shows the reason and stays on the branch page when the server refuses the deletion", async () => {
    // GIVEN
    respondToDelete({
      data: { BranchDelete: null },
      errors: [
        {
          message: "You are not allowed to delete a branch you did not create",
          path: ["BranchDelete"],
          extensions: { code: "PERMISSION_DENIED", http_status: 403, data: {} },
        },
      ],
    });
    const component = await render(
      <BranchDeleteButton branch={generateBranch({ name: "feature" })} />
    );
    await component.getByRole("button", { name: "Delete" }).click();

    // WHEN
    await component.getByRole("dialog").getByRole("button", { name: "Delete" }).click();

    // THEN
    await expect
      .element(component.getByText("You are not allowed to delete a branch you did not create"))
      .toBeVisible();
    expect(currentUrl()).toBe("/branches/feature?branch=feature");
  });

  test("shows the reason once when the deletion fails for another cause than a permission", async () => {
    // GIVEN
    respondToDelete({
      data: { BranchDelete: null },
      errors: [
        {
          message: "Branch feature is being merged",
          path: ["BranchDelete"],
          extensions: { code: "VALIDATION_ERROR", http_status: 422, data: {} },
        },
      ],
    });
    const component = await render(
      <BranchDeleteButton branch={generateBranch({ name: "feature" })} />
    );
    await component.getByRole("button", { name: "Delete" }).click();

    // WHEN
    await component.getByRole("dialog").getByRole("button", { name: "Delete" }).click();

    // THEN
    await expect.element(component.getByRole("dialog")).not.toBeInTheDocument();
    const reason = component.getByText("Branch feature is being merged");
    await expect.element(reason.first()).toBeVisible();
    expect(reason.elements()).toHaveLength(1);
  });
});
