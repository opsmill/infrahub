import { afterEach, describe, expect, it, vi } from "vitest";

import { getPermission } from "@/entities/permission/domain/rules/get-permission";
import { useGetObjectPermissions } from "@/entities/permission/ui/queries/get-object-permissions.query";

import { render } from "../../../../../../tests/components/render";
import { generateNodePermissionData } from "../../../../../../tests/fake/permission";
import { ToolbarDissociateAction } from "./toolbar-dissociate-action";

vi.mock("@/entities/permission/ui/queries/get-object-permissions.query", () => ({
  useGetObjectPermissions: vi.fn(),
}));

function mockPermission(update: "ALLOW" | "DENY") {
  vi.mocked(useGetObjectPermissions).mockReturnValue({
    data: getPermission(undefined, {
      node: generateNodePermissionData({ fields: [{ field: "tags", update }] }),
    }),
  } as unknown as ReturnType<typeof useGetObjectPermissions>);
}

const renderAction = () =>
  render(
    <ToolbarDissociateAction
      objectId="device-1"
      parentKind="TestDevice"
      relationshipLabel="Tags"
      relationshipName="tags"
      relationshipIds={["tag-1"]}
    />
  );

afterEach(() => {
  vi.clearAllMocks();
});

describe("ToolbarDissociateAction", () => {
  it("asks for the decisions of the parent node", async () => {
    // GIVEN
    mockPermission("ALLOW");

    // WHEN
    await renderAction();

    // THEN
    expect(useGetObjectPermissions).toHaveBeenCalledWith({
      objectKind: "TestDevice",
      objectId: "device-1",
    });
  });

  it("refuses dissociating when the user cannot change this relationship of the node", async () => {
    // GIVEN
    mockPermission("DENY");

    // WHEN
    const component = await renderAction();

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Dissociate" }))
      .toHaveAttribute("aria-disabled", "true");
  });

  it("lets the user dissociate from a relationship of the node they can change", async () => {
    // GIVEN
    mockPermission("ALLOW");

    // WHEN
    const component = await renderAction();

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Dissociate" }))
      .not.toHaveAttribute("aria-disabled");
  });
});
