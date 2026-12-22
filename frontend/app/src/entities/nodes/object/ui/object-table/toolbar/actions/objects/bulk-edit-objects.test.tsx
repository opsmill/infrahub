import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { updateObject } from "@/entities/nodes/object/domain/use-cases/update-object";
import {
  ObjectTableContext,
  type ObjectTableContextProps,
} from "@/entities/nodes/object/ui/object-table/object-table-context";
import { BulkEditObjects } from "@/entities/nodes/object/ui/object-table/toolbar/actions/objects/bulk-edit-objects";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { getNumberPools } from "@/entities/resource-manager/domain/use-cases/get-number-pools";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import {
  genericSchemasAtom,
  nodeSchemasAtom,
  profileSchemasAtom,
  templateSchemasAtom,
} from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../../../../tests/components/render";
import { generateRelationshipNode } from "../../../../../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
} from "../../../../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/domain/use-cases/update-object");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");
vi.mock("@/entities/resource-manager/domain/use-cases/get-number-pools");

const NETOPS = generateRelationshipNode({
  id: "group-netops",
  display_label: "NetOps",
  __typename: "CoreAccountGroup",
});
const CRM = generateRelationshipNode({
  id: "account-crm",
  display_label: "CRM Synchronization",
  __typename: "CoreAccount",
});

const descriptionAttribute = generateAttributeSchema({
  name: "description",
  label: "Description",
  optional: true,
  order_weight: 1000,
});

const deviceSchema = generateNodeSchema({
  kind: "TestDevice",
  name: "Device",
  label: "Device",
  namespace: "Test",
  attributes: [
    descriptionAttribute,
    generateAttributeSchema({
      name: "status",
      label: "Status",
      optional: false,
      order_weight: 2000,
    }),
  ],
  relationships: [
    generateRelationshipSchema({
      name: "tags",
      label: "Tags",
      peer: "BuiltinTag",
      cardinality: "many",
      order_weight: 3000,
    }),
  ],
});

const profileSchema = generateProfileSchema({
  kind: "ProfileTestDevice",
  name: "TestDevice",
  label: "Profile Device",
  namespace: "Profile",
  attributes: [
    generateAttributeSchema({
      name: "profile_name",
      label: "Profile Name",
      unique: true,
      optional: false,
      order_weight: 100,
    }),
    generateAttributeSchema({
      name: "profile_priority",
      label: "Profile Priority",
      kind: "Number",
      order_weight: 200,
    }),
    descriptionAttribute,
    generateAttributeSchema({ name: "notes", label: "Notes", order_weight: 2000 }),
  ],
  relationships: [],
});

const DEVICES: Array<NodeCore> = [
  { id: "device-1", display_label: "atl1-edge1", __typename: "TestDevice" },
  { id: "device-2", display_label: "atl1-edge2", __typename: "TestDevice" },
];

const PROFILES: Array<NodeCore> = [
  { id: "profile-1", display_label: "edge", __typename: "ProfileTestDevice" },
];

const SELECTED_OBJECTS_CARD_PLACE = { width: 420, marginTop: 1200 };

const renderBulkEdit = (schema: ModelSchema, selectedRows: Array<NodeCore>) =>
  render(
    <ObjectTableContext value={{ selectedSchema: schema } as ObjectTableContextProps}>
      <div style={SELECTED_OBJECTS_CARD_PLACE}>
        <BulkEditObjects selectedRows={selectedRows} />
      </div>
    </ObjectTableContext>
  );

type Component = Awaited<ReturnType<typeof renderBulkEdit>>;

const pick = async (component: Component, pickerName: string, option: string) => {
  await component.getByRole("button", { name: pickerName, exact: true }).click();
  await component.getByRole("option", { name: option, exact: true }).click();
  await userEvent.keyboard("{Escape}");
};

const updatedData = () => vi.mocked(updateObject).mock.calls.map(([{ data }]) => data);

const optionNamesOf = (component: Component) =>
  component
    .getByRole("option")
    .elements()
    .map((option) => option.textContent);

const WARNING = "Saving stops the selected objects from inheriting owners for";

describe("bulk edit of owners and sources", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
      generateNodeSchema({ kind: "CoreAccount", name: "Account", namespace: "Core" }),
      deviceSchema,
    ]);
    store.set(profileSchemasAtom, [profileSchema]);
    store.set(templateSchemasAtom, []);
    store.set(genericSchemasAtom, []);
    vi.mocked(updateObject).mockImplementation(async ({ data }) => ({
      id: data.id as string,
      display_label: "updated",
      __typename: "TestDevice",
    }));
    vi.mocked(getNumberPools).mockResolvedValue([]);
    vi.mocked(getRelationships).mockImplementation(async ({ peer }) => {
      if (peer === "LineageOwner") return [NETOPS];
      if (peer === "LineageSource") return [CRM];
      return [];
    });
  });

  afterEach(async () => {
    await cleanup();
    store.set(nodeSchemasAtom, []);
    store.set(profileSchemasAtom, []);
    vi.resetAllMocks();
  });

  test("every owner and source of the selected objects starts as left unchanged", async () => {
    // WHEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);

    // THEN
    await expect
      .element(component.getByTestId("object-metadata"))
      .toHaveAccessibleDescription("Device metadata: owners left unchanged");
    await expect
      .element(component.getByTestId("field-metadata-description"))
      .toHaveAccessibleDescription("Description: owners left unchanged");
    await expect
      .element(component.getByTestId("field-metadata-status"))
      .toHaveAccessibleDescription("Status: owners left unchanged");
    expect(component.getByText(WARNING).query()).toBeNull();
  });

  test("a Save without changes sends nothing and keeps the form open", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByRole("button", { name: "Save" }).click();

    // WHEN
    await component.getByRole("textbox", { name: "Description" }).fill("Edge router");
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(updatedData).toStrictEqual([
      { id: "device-1", description: { value: "Edge router" } },
      { id: "device-2", description: { value: "Edge router" } },
    ]);
  });

  test("the owners picker offers to leave the owners unchanged, inherit them or have no owner", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("object-metadata").click();

    // WHEN
    await component.getByRole("button", { name: "Owners", exact: true }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    expect(optionNamesOf(component)).toEqual([
      "Leave unchanged",
      "Inherited",
      "No owner",
      "NetOps",
    ]);
  });

  test("the sources picker offers to leave the sources unchanged or have no source, and no inherit choice", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("object-metadata").click();

    // WHEN
    await component.getByRole("button", { name: "Sources", exact: true }).click();

    // THEN
    await expect
      .element(component.getByRole("option", { name: "CRM Synchronization" }))
      .toBeVisible();
    expect(optionNamesOf(component)).toEqual([
      "Leave unchanged",
      "No source",
      "CRM Synchronization",
    ]);
  });

  test("sets the owners of every selected object and leaves their sources unchanged", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("object-metadata").click();
    await pick(component, "Owners", "NetOps");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(updatedData).toStrictEqual([
      { id: "device-1", node_metadata: { owners: [{ id: "group-netops" }] } },
      { id: "device-2", node_metadata: { owners: [{ id: "group-netops" }] } },
    ]);
  });

  test("makes a field of every selected object inherit its owners again", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("field-metadata-description").click();
    await pick(component, "Owners", "Inherited");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(updatedData).toStrictEqual([
      { id: "device-1", description: { owners: null } },
      { id: "device-2", description: { owners: null } },
    ]);
  });

  test("clears the sources of a field on every selected object", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("field-metadata-description").click();
    await pick(component, "Sources", "No source");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(updatedData).toStrictEqual([
      { id: "device-1", description: { sources: [] } },
      { id: "device-2", description: { sources: [] } },
    ]);
  });

  test("shows a field left with no source as changed", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("field-metadata-description").click();

    // WHEN
    await pick(component, "Sources", "No source");

    // THEN
    await expect
      .element(component.getByTestId("field-metadata-description"))
      .toHaveAccessibleDescription("Description: owners left unchanged, no source, changed");
  });

  test("sends a field's new value and its owners together", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("field-metadata-description").click();
    await pick(component, "Owners", "No owner");

    // WHEN
    await component.getByRole("textbox", { name: "Description" }).fill("Edge router");
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(updatedData).toStrictEqual([
      { id: "device-1", description: { value: "Edge router", owners: [] } },
      { id: "device-2", description: { value: "Edge router", owners: [] } },
    ]);
  });

  test("sets the owners of a required field without a value", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("field-metadata-status").click();
    await pick(component, "Owners", "NetOps");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(updatedData).toStrictEqual([
      { id: "device-1", status: { owners: [{ id: "group-netops" }] } },
      { id: "device-2", status: { owners: [{ id: "group-netops" }] } },
    ]);
  });

  test("sets the owners of a relationship of many peers from the field that adds peers, without changing its peers", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("field-metadata-tags").click();
    expect(component.getByTestId("field-metadata-tags").elements()).toHaveLength(1);
    await pick(component, "Sources", "CRM Synchronization");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(updatedData).toStrictEqual([
      { id: "device-1", tags: { sources: [{ id: "account-crm" }] } },
      { id: "device-2", tags: { sources: [{ id: "account-crm" }] } },
    ]);
  });

  test("going back to leave unchanged sends nothing for that part", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("object-metadata").click();
    await pick(component, "Owners", "NetOps");
    await pick(component, "Owners", "Leave unchanged");
    await pick(component, "Sources", "No source");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(updatedData).toStrictEqual([
      { id: "device-1", node_metadata: { sources: [] } },
      { id: "device-2", node_metadata: { sources: [] } },
    ]);
  });

  test.each([
    ["No owner", "Device metadata"],
    ["NetOps", "Device metadata"],
  ])(
    "warns that the selected objects stop inheriting their owners when they get %s",
    async (option, label) => {
      // GIVEN
      const component = await renderBulkEdit(deviceSchema, DEVICES);
      await component.getByTestId("object-metadata").click();

      // WHEN
      await pick(component, "Owners", option);

      // THEN
      await expect
        .element(component.getByRole("status"))
        .toHaveTextContent(`${WARNING}: ${label}.`);
    }
  );

  test("names every part whose owners stop being inherited in the warning", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("field-metadata-description").click();
    await pick(component, "Owners", "No owner");
    await component.getByTestId("field-metadata-description").click();
    await component.getByTestId("field-metadata-tags").click();

    // WHEN
    await pick(component, "Owners", "NetOps");

    // THEN
    await expect
      .element(component.getByRole("status"))
      .toHaveTextContent(`${WARNING}: Description, Tags.`);
  });

  test("names a relationship of many peers by its own label in the warning, not by the field that adds peers", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("field-metadata-tags").click();

    // WHEN
    await pick(component, "Owners", "No owner");

    // THEN
    await expect.element(component.getByRole("status")).toHaveTextContent(`${WARNING}: Tags.`);
  });

  test.each([["Inherited"], ["Leave unchanged"]])(
    "does not warn when the owners are set to %s",
    async (option) => {
      // GIVEN
      const component = await renderBulkEdit(deviceSchema, DEVICES);
      await component.getByTestId("object-metadata").click();

      // WHEN
      await pick(component, "Owners", option);

      // THEN
      await expect.element(component.getByRole("status")).toBeEmptyDOMElement();
    }
  );

  test("does not warn when only the sources change", async () => {
    // GIVEN
    const component = await renderBulkEdit(deviceSchema, DEVICES);
    await component.getByTestId("object-metadata").click();

    // WHEN
    await pick(component, "Sources", "No source");

    // THEN
    await expect.element(component.getByRole("status")).toBeEmptyDOMElement();
  });
});

describe("bulk edit of the owners and sources of profiles", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
      deviceSchema,
    ]);
    store.set(profileSchemasAtom, [profileSchema]);
    store.set(templateSchemasAtom, []);
    store.set(genericSchemasAtom, []);
    vi.mocked(updateObject).mockImplementation(async ({ data }) => ({
      id: data.id as string,
      display_label: "updated",
      __typename: "ProfileTestDevice",
    }));
    vi.mocked(getNumberPools).mockResolvedValue([]);
    vi.mocked(getRelationships).mockImplementation(async ({ peer }) =>
      peer === "LineageOwner" ? [NETOPS] : []
    );
  });

  afterEach(async () => {
    await cleanup();
    store.set(nodeSchemasAtom, []);
    store.set(profileSchemasAtom, []);
    vi.resetAllMocks();
  });

  test("a profile's own metadata, what it gives to its objects and to each field they have all start as left unchanged", async () => {
    // WHEN
    const component = await renderBulkEdit(profileSchema, PROFILES);

    // THEN
    await expect
      .element(component.getByTestId("object-metadata"))
      .toHaveAccessibleDescription("Profile metadata: owners left unchanged");
    await expect
      .element(component.getByTestId("target-metadata"))
      .toHaveAccessibleDescription("Device metadata: owners left unchanged");
    await expect
      .element(component.getByTestId("field-metadata-description"))
      .toHaveAccessibleDescription(
        "Description. Profile: owners left unchanged. Target: owners left unchanged"
      );
    await expect
      .element(component.getByTestId("field-metadata-notes"))
      .toHaveAccessibleDescription("Notes. Profile: owners left unchanged");
    expect(component.getByTestId("field-metadata-profile_priority").query()).toBeNull();
  });

  test("sets the owners every selected profile gives to its objects", async () => {
    // GIVEN
    const component = await renderBulkEdit(profileSchema, PROFILES);
    await component.getByTestId("target-metadata").click();
    await pick(component, "Owners", "NetOps");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(updatedData)
      .toStrictEqual([
        { id: "profile-1", node_metadata: { target_owners: [{ id: "group-netops" }] } },
      ]);
  });

  test("does not warn when a profile gives owners to its objects", async () => {
    // GIVEN
    const component = await renderBulkEdit(profileSchema, PROFILES);
    await component.getByTestId("target-metadata").click();

    // WHEN
    await pick(component, "Owners", "NetOps");

    // THEN
    await expect.element(component.getByRole("status")).toBeEmptyDOMElement();
  });

  test("a profile's own owners offer no owner and no inherit choice, since a profile inherits nothing", async () => {
    // GIVEN
    const component = await renderBulkEdit(profileSchema, PROFILES);
    await component.getByTestId("object-metadata").click();

    // WHEN
    await component.getByRole("button", { name: "Owners", exact: true }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    expect(optionNamesOf(component)).toEqual(["Leave unchanged", "No owner", "NetOps"]);
  });

  test("removes the own owners of every selected profile", async () => {
    // GIVEN
    const component = await renderBulkEdit(profileSchema, PROFILES);
    await component.getByTestId("object-metadata").click();
    await pick(component, "Owners", "No owner");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(updatedData)
      .toStrictEqual([{ id: "profile-1", node_metadata: { owners: null } }]);
  });

  test("does not warn when the own owners of a profile change, since a profile inherits nothing", async () => {
    // GIVEN
    const component = await renderBulkEdit(profileSchema, PROFILES);
    await component.getByTestId("object-metadata").click();

    // WHEN
    await pick(component, "Owners", "NetOps");

    // THEN
    await expect.element(component.getByRole("status")).toBeEmptyDOMElement();
  });

  test("sets a field's own owners on the field and what the profile gives to that field in the node metadata", async () => {
    // GIVEN
    const component = await renderBulkEdit(profileSchema, PROFILES);
    await component.getByTestId("field-metadata-description").click();
    await pick(component, "Profile owners", "No owner");
    await pick(component, "Target owners", "Same owner as object");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(updatedData).toStrictEqual([
      {
        id: "profile-1",
        description: { owners: [] },
        node_metadata: { target_field_owners: [{ field: "description", owners: null }] },
      },
    ]);
  });

  test("a field's metadata button keeps showing what the profile gives once it is set back to the same owner as object", async () => {
    // GIVEN
    const component = await renderBulkEdit(profileSchema, PROFILES);
    await component.getByTestId("field-metadata-description").click();

    // WHEN
    await pick(component, "Target owners", "Same owner as object");

    // THEN
    const shownGroups = [
      ...component
        .getByTestId("field-metadata-description")
        .element()
        .querySelectorAll("[data-lineage-metadata-scope]"),
    ].map((scope) => scope.getAttribute("data-lineage-metadata-scope"));
    expect(shownGroups).toEqual(["target"]);
  });

  test("warns that a field of the selected profiles stops taking the profile's owners", async () => {
    // GIVEN
    const component = await renderBulkEdit(profileSchema, PROFILES);
    await component.getByTestId("field-metadata-description").click();

    // WHEN
    await pick(component, "Profile owners", "No owner");

    // THEN
    await expect
      .element(component.getByRole("status"))
      .toHaveTextContent(`${WARNING}: Description.`);
  });
});
