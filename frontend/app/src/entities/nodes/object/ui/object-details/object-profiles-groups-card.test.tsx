import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { store } from "@/shared/stores";

import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { getProfiles } from "@/entities/nodes/profiles/domain/use-cases/get-profiles";
import type { FieldPermissionData } from "@/entities/permission/domain/model/permission";
import { getPermission } from "@/entities/permission/domain/rules/get-permission";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import {
  generateFieldMetadata,
  generateRelationshipNodeWithMetadata,
} from "../../../../../../tests/fake/node";
import { generateNodePermissionData } from "../../../../../../tests/fake/permission";
import { generateNodeSchema } from "../../../../../../tests/fake/schema";
import { ObjectProfilesGroupsCard } from "./object-profiles-groups-card";

vi.mock("@/entities/nodes/profiles/domain/use-cases/get-profiles");
vi.mock("@/entities/nodes/object/ui/object-edit/object-item-edit-paginated", () => ({
  default: () => null,
}));
vi.mock("@/entities/groups/ui/groups-manager", () => ({
  GroupsManager: () => null,
}));

const deviceSchema = generateNodeSchema({
  kind: "TestDevice",
  namespace: "Test",
  name: "Device",
  label: "Device",
  generate_profile: true,
});

const device: NodeObjectWithMetadata = {
  id: "device-1",
  __typename: "TestDevice",
  display_label: "atl1-edge",
};

const profiles = {
  edges: [
    generateRelationshipNodeWithMetadata({
      node: { id: "profile-1", __typename: "ProfileTestDevice", display_label: "edge-default" },
    }),
  ],
  ...generateFieldMetadata(),
};

const groups = {
  edges: [
    generateRelationshipNodeWithMetadata({
      node: { id: "group-1", __typename: "CoreStandardGroup", display_label: "edge-routers" },
    }),
  ],
  ...generateFieldMetadata(),
};

const renderCard = (objectData: NodeObjectWithMetadata, fields: Array<FieldPermissionData>) =>
  render(
    <ObjectProfilesGroupsCard
      objectSchema={deviceSchema}
      objectData={objectData}
      permission={getPermission(undefined, { node: generateNodePermissionData({ fields }) })}
    />
  );

const initialNodeSchemas = store.get(nodeSchemasAtom);

beforeAll(() => {
  store.set(nodeSchemasAtom, [deviceSchema]);
});

afterAll(() => {
  store.set(nodeSchemasAtom, initialNodeSchemas);
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("ObjectProfilesGroupsCard", () => {
  it("opens the edit form from Profiles when the user can change the profiles of this node", async () => {
    // GIVEN
    vi.mocked(getProfiles).mockResolvedValue([
      { id: "profile-1", __typename: "ProfileTestDevice", display_label: "edge-default" },
    ]);
    const component = await renderCard(
      { ...device, member_of_groups: groups } as NodeObjectWithMetadata,
      [{ field: "profiles", update: "ALLOW" }]
    );

    // WHEN
    await component.getByText("-", { exact: true }).click();

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "Edit atl1-edge", exact: true }))
      .toBeVisible();
  });

  it("does not open the edit form from Profiles when the user cannot change the profiles of this node", async () => {
    // GIVEN
    vi.mocked(getProfiles).mockResolvedValue([
      { id: "profile-1", __typename: "ProfileTestDevice", display_label: "edge-default" },
    ]);
    const component = await renderCard(
      { ...device, member_of_groups: groups } as NodeObjectWithMetadata,
      [{ field: "profiles", update: "DENY" }]
    );

    // WHEN
    await component.getByText("-", { exact: true }).click();

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "Edit atl1-edge", exact: true }))
      .not.toBeInTheDocument();
  });

  it("opens the groups when the user can change the groups of this node", async () => {
    // GIVEN
    const component = await renderCard({ ...device, profiles } as NodeObjectWithMetadata, [
      { field: "member_of_groups", update: "ALLOW" },
    ]);

    // WHEN
    await component.getByText("-", { exact: true }).click();

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "Manage groups", exact: true }))
      .toBeVisible();
  });

  it("does not open the groups when the user cannot change the groups of this node", async () => {
    // GIVEN
    const component = await renderCard({ ...device, profiles } as NodeObjectWithMetadata, [
      { field: "member_of_groups", update: "DENY" },
    ]);

    // WHEN
    await component.getByText("-", { exact: true }).click();

    // THEN
    await expect
      .element(component.getByRole("heading", { name: "Manage groups", exact: true }))
      .not.toBeInTheDocument();
  });
});
