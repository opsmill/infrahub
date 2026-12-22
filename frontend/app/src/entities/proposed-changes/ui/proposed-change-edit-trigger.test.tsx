import { afterEach, describe, expect, it, vi } from "vitest";

import { getPermission } from "@/entities/permission/domain/rules/get-permission";
import { useGetObjectPermissions } from "@/entities/permission/ui/queries/get-object-permissions.query";
import { PROPOSED_CHANGE_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change";

import { render } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";
import { generateNodePermissionData } from "../../../../tests/fake/permission";
import { ProposedChangeEditTrigger } from "./proposed-change-edit-trigger";

vi.mock("@/entities/permission/ui/queries/get-object-permissions.query", () => ({
  useGetObjectPermissions: vi.fn(),
}));
vi.mock("@/entities/proposed-changes/ui/proposed-change-edit-form", () => ({
  ProposedChangeEditForm: () => null,
}));

const proposedChange = {
  id: "proposed-change-1",
  display_label: "Add edge routers",
  __typename: PROPOSED_CHANGE_OBJECT,
  state: { value: "open" },
};

function mockNodeUpdate(update: "ALLOW" | "DENY") {
  vi.mocked(useGetObjectPermissions).mockReturnValue({
    isPending: false,
    data: getPermission(undefined, { node: generateNodePermissionData({ update }) }),
  } as unknown as ReturnType<typeof useGetObjectPermissions>);
}

afterEach(() => {
  vi.clearAllMocks();
});

describe("ProposedChangeEditTrigger", () => {
  it("asks for the decisions of this proposed change", async () => {
    // GIVEN
    mockNodeUpdate("ALLOW");

    // WHEN
    await render(<ProposedChangeEditTrigger proposedChangesDetails={proposedChange} />);

    // THEN
    expect(useGetObjectPermissions).toHaveBeenCalledWith({
      objectKind: PROPOSED_CHANGE_OBJECT,
      objectId: "proposed-change-1",
    });
  });

  it("explains that the user cannot update this proposed change", async () => {
    // GIVEN
    mockNodeUpdate("DENY");
    const component = await render(
      <ProposedChangeEditTrigger proposedChangesDetails={proposedChange} />
    );
    await initPointerTracking(component.locator);

    // WHEN
    await component.getByTestId("edit-button").hover();

    // THEN
    await expect
      .element(component.getByTestId("edit-button"))
      .toHaveAttribute("aria-disabled", "true");
    await expect
      .element(
        component.getByRole("tooltip", { name: "You don't have permission to update this object." })
      )
      .toBeVisible();
  });

  it("lets the user edit a proposed change they can update", async () => {
    // GIVEN
    mockNodeUpdate("ALLOW");

    // WHEN
    const component = await render(
      <ProposedChangeEditTrigger proposedChangesDetails={proposedChange} />
    );

    // THEN
    await expect.element(component.getByTestId("edit-button")).not.toHaveAttribute("aria-disabled");
  });
});
