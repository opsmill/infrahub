import { useQueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import { getPermission } from "@/entities/permission/domain/rules/get-permission";
import { getObjectPermissions } from "@/entities/permission/domain/use-cases/get-object-permissions";

import { render } from "../../../../tests/components/render";
import { generateNodePermissionData, generatePermission } from "../../../../tests/fake/permission";
import { RequireObjectPermissions } from "./require-object-permissions";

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
