import { useQueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import { getFieldDecision } from "@/entities/permission/domain/rules/get-field-decision";
import { getPermission } from "@/entities/permission/domain/rules/get-permission";
import { getObjectPermissions } from "@/entities/permission/domain/use-cases/get-object-permissions";
import { hasGlobalPermission } from "@/entities/permission/domain/use-cases/has-global-permission";

import { renderOnWorkingBranch as render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";
import { generateNodePermissionData, generatePermission } from "../../../../tests/fake/permission";
import { RequireObjectPermissions } from "./require-object-permissions";

vi.mock("@/entities/permission/domain/use-cases/has-global-permission");
vi.mock("@/entities/permission/domain/use-cases/get-object-permissions");

afterEach(() => {
  vi.clearAllMocks();
});

function RefreshObjectsButton() {
  const queryClient = useQueryClient();

  return (
    <button
      type="button"
      onClick={() => queryClient.invalidateQueries({ queryKey: objectQueryKeys.all })}
    >
      Refresh objects
    </button>
  );
}

describe("RequireObjectPermissions", () => {
  it.each([true, false])(
    "combines the default branch grant (%s) with kind and field decisions",
    async (allowed) => {
      let resolveGrant!: (allowed: boolean) => void;
      vi.mocked(hasGlobalPermission).mockReturnValue(
        new Promise<boolean>((resolve) => {
          resolveGrant = resolve;
        })
      );
      vi.mocked(getObjectPermissions).mockResolvedValue(
        getPermission(undefined, {
          node: generateNodePermissionData({
            delete: "DENY",
            fields: [{ field: "name", update: "ALLOW" }],
          }),
        })
      );
      const component = await render(
        <CurrentBranchProvider
          value={{
            currentBranch: generateBranch({ is_default: true }),
            setCurrentBranch: () => {},
          }}
        >
          <RequireObjectPermissions objectKind="TestDevice" objectId="device-1">
            {({ permission }) => (
              <>
                <button type="button" disabled={!permission.create.isAllowed}>
                  Create
                </button>
                <button
                  type="button"
                  disabled={!getFieldDecision({ permission, fieldName: "name" }).isAllowed}
                >
                  Rename
                </button>
                <button type="button" disabled={!(permission.node ?? permission).delete.isAllowed}>
                  Delete
                </button>
              </>
            )}
          </RequireObjectPermissions>
        </CurrentBranchProvider>
      );
      expect(component.getByRole("button", { name: "Create" }).query()).toBeNull();
      resolveGrant(allowed);
      for (const name of ["Create", "Rename"]) {
        await expect
          .element(component.getByRole("button", { name }))
          .toHaveProperty("disabled", !allowed);
      }
      await expect.element(component.getByRole("button", { name: "Delete" })).toBeDisabled();
      expect(hasGlobalPermission).toHaveBeenCalledWith("edit_default_branch");
    }
  );

  it("keeps the object update denial when the default branch also denies writes", async () => {
    vi.mocked(hasGlobalPermission).mockResolvedValue(false);
    vi.mocked(getObjectPermissions).mockResolvedValue(
      getPermission([
        {
          node: {
            kind: "CoreReadOnlyRepository",
            view: "ALLOW",
            create: "DENY",
            update: "DENY",
            delete: "DENY",
          },
        },
      ])
    );
    const component = await render(
      <CurrentBranchProvider
        value={{ currentBranch: generateBranch({ is_default: true }), setCurrentBranch: () => {} }}
      >
        <RequireObjectPermissions objectKind="CoreReadOnlyRepository" objectId="repo-1">
          {({ permission }) => <p>{permission.update.message}</p>}
        </RequireObjectPermissions>
      </CurrentBranchProvider>
    );
    await expect
      .element(component.getByText("You don't have permission to update this object."))
      .toBeVisible();
  });

  it("blocks default branch writes during another branch's merge even with an edit grant", async () => {
    vi.mocked(hasGlobalPermission).mockResolvedValue(true);
    vi.mocked(getObjectPermissions).mockResolvedValue(generatePermission());
    const component = await render(
      <CurrentBranchProvider
        value={{
          currentBranch: generateBranch({ is_default: true }),
          mergeProtection: "MERGING",
          setCurrentBranch: () => {},
        }}
      >
        <RequireObjectPermissions objectKind="TestDevice">
          {({ permission }) => <p>{permission.update.message}</p>}
        </RequireObjectPermissions>
      </CurrentBranchProvider>
    );
    await expect
      .element(component.getByText("Cannot edit objects while the branch is merging."))
      .toBeVisible();
  });

  it("gives its content the decisions of the node it shows", async () => {
    // GIVEN
    vi.mocked(getObjectPermissions).mockResolvedValue(
      getPermission(undefined, { node: generateNodePermissionData({ delete: "DENY" }) })
    );

    // WHEN
    const component = await render(
      <RequireObjectPermissions objectKind="TestDevice" objectId="device-1">
        {({ permission }) => <p>{permission.node?.delete.message}</p>}
      </RequireObjectPermissions>
    );

    // THEN
    await expect
      .element(component.getByText("You don't have permission to delete this object."))
      .toBeVisible();
    expect(getObjectPermissions).toHaveBeenCalledWith(
      expect.objectContaining({ kind: "TestDevice", objectId: "device-1" })
    );
  });

  it("asks only for the kind decisions on a page without one node", async () => {
    // GIVEN
    vi.mocked(getObjectPermissions).mockResolvedValue(generatePermission());

    // WHEN
    const component = await render(
      <RequireObjectPermissions objectKind="TestDevice">
        <p>Devices</p>
      </RequireObjectPermissions>
    );

    // THEN
    await expect.element(component.getByText("Devices")).toBeVisible();
    expect(hasGlobalPermission).not.toHaveBeenCalled();
    expect(getObjectPermissions).toHaveBeenCalledWith(
      expect.objectContaining({ kind: "TestDevice", objectId: undefined })
    );
  });

  it("refuses the page when the user cannot view the kind", async () => {
    // GIVEN
    vi.mocked(getObjectPermissions).mockResolvedValue(generatePermission({ view: false }));

    // WHEN
    const component = await render(
      <RequireObjectPermissions objectKind="TestDevice" objectId="device-1">
        <p>Device details</p>
      </RequireObjectPermissions>
    );

    // THEN
    await expect.element(component.getByText("You can't access this view")).toBeVisible();
    await expect.element(component.getByText("Device details")).not.toBeInTheDocument();
  });

  it("keeps the page when reloading the decisions of its node fails", async () => {
    // GIVEN
    vi.mocked(getObjectPermissions)
      .mockResolvedValueOnce(generatePermission())
      .mockRejectedValueOnce(new Error("Network error"));
    const component = await render(
      <RequireObjectPermissions objectKind="TestDevice" objectId="device-1">
        <p>Device details</p>
        <RefreshObjectsButton />
      </RequireObjectPermissions>
    );
    await expect.element(component.getByText("Device details")).toBeVisible();

    // WHEN
    await component.getByRole("button", { name: "Refresh objects" }).click();

    // THEN
    await vi.waitFor(() => expect(getObjectPermissions).toHaveBeenCalledTimes(2));
    await expect.element(component.getByText("Device details")).toBeVisible();
    await expect.element(component.getByText("Network error")).not.toBeInTheDocument();
  });
});
