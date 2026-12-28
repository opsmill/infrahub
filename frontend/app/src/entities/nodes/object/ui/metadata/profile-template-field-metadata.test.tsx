import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import ObjectForm from "@/shared/components/form/object-form";
import { store } from "@/shared/stores";

import type {
  LineageMetadata,
  LineageMetadataNodes,
  Ownership,
  TargetLineageMetadata,
} from "@/entities/nodes/object/domain/model/node-metadata";
import { createObject } from "@/entities/nodes/object/domain/use-cases/create-object";
import {
  getObjectForEditing,
  type ObjectForEditing,
} from "@/entities/nodes/object/domain/use-cases/get-object-for-editing";
import { updateObject } from "@/entities/nodes/object/domain/use-cases/update-object";
import ObjectEdit from "@/entities/nodes/object/ui/object-edit/object-item-edit-paginated";
import { getProfiles } from "@/entities/nodes/profiles/domain/use-cases/get-profiles";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { getNumberPools } from "@/entities/resource-manager/domain/use-cases/get-number-pools";
import {
  genericSchemasAtom,
  nodeSchemasAtom,
  profileSchemasAtom,
  templateSchemasAtom,
} from "@/entities/schema/stores/schema.atom";

import { renderOnWorkingBranch as render } from "../../../../../../tests/components/render";
import { initPointerTracking } from "../../../../../../tests/components/utils";
import {
  generateNodeAttributeWithMetadata,
  generateRelationshipNode,
} from "../../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
  generateTemplateSchema,
} from "../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/domain/use-cases/create-object");
vi.mock("@/entities/nodes/object/domain/use-cases/get-object-for-editing");
vi.mock("@/entities/nodes/object/domain/use-cases/update-object");
vi.mock("@/entities/nodes/profiles/domain/use-cases/get-profiles");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");
vi.mock("@/entities/resource-manager/domain/use-cases/get-number-pools");

const group = (id: string, display_label: string) =>
  generateRelationshipNode({ id, display_label, __typename: "CoreAccountGroup" });

const NETOPS = group("group-netops", "NetOps");
const ARCHITECTURE = group("group-architecture", "Architecture");
const CRM = generateRelationshipNode({
  id: "account-crm",
  display_label: "CRM Synchronization",
  __typename: "CoreAccount",
});
const EDGE_PROFILE = generateRelationshipNode({
  id: "profile-edge",
  display_label: "Edge profile",
  __typename: "ProfileTestDevice",
});

const NO_SOURCE: LineageMetadataNodes = { nodes: [], deletedIds: [] };

const ownOwners = (...nodes: Array<typeof NETOPS>): Ownership => ({
  status: "has-owners",
  origin: { from: "self" },
  owners: { nodes, deletedIds: [] },
});

const descriptionAttribute = generateAttributeSchema({
  name: "description",
  label: "Description",
  optional: true,
  order_weight: 3000,
});

const platformRelationship = generateRelationshipSchema({
  name: "platform",
  label: "Platform",
  peer: "TestPlatform",
  kind: "Attribute",
  cardinality: "one",
  optional: true,
  order_weight: 4000,
});

const tagsRelationship = generateRelationshipSchema({
  name: "tags",
  label: "Tags",
  peer: "TestTag",
  kind: "Attribute",
  cardinality: "many",
  optional: true,
  order_weight: 5000,
});

const groupsRelationship = generateRelationshipSchema({
  name: "member_of_groups",
  label: "Member of groups",
  peer: "CoreGroup",
  kind: "Group",
  cardinality: "many",
  optional: true,
  order_weight: 6000,
});

const deviceSchema = generateNodeSchema({
  kind: "TestDevice",
  name: "Device",
  label: "Device",
  namespace: "Test",
  attributes: [descriptionAttribute],
  relationships: [platformRelationship, tagsRelationship, groupsRelationship],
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
      optional: false,
      order_weight: 1000,
    }),
    generateAttributeSchema({
      name: "profile_priority",
      label: "Profile Priority",
      kind: "Number",
      optional: true,
      order_weight: 2000,
    }),
    descriptionAttribute,
  ],
  relationships: [platformRelationship, tagsRelationship, groupsRelationship],
});

const templateSchema = generateTemplateSchema({
  kind: "TemplateTestDevice",
  name: "TestDevice",
  label: "Object template Device",
  namespace: "Template",
  attributes: [
    generateAttributeSchema({
      name: "template_name",
      label: "Template Name",
      optional: false,
      order_weight: 1000,
    }),
    descriptionAttribute,
  ],
  relationships: [],
});

const interfaceSchema = generateNodeSchema({
  kind: "TestInterface",
  name: "Interface",
  label: "Interface",
  namespace: "Test",
  attributes: [descriptionAttribute],
  relationships: [
    generateRelationshipSchema({
      name: "device",
      label: "Device",
      peer: "TestDevice",
      kind: "Parent",
      cardinality: "one",
    }),
  ],
});

const componentTemplateSchema = generateTemplateSchema({
  ...templateSchema,
  kind: "TemplateTestInterface",
  name: "TestInterface",
  label: "Object template Interface",
  relationships: [
    generateRelationshipSchema({
      name: "device",
      label: "Device",
      peer: "TemplateTestDevice",
      kind: "Parent",
      cardinality: "one",
    }),
  ],
});

const otherSchemas = [
  generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
  generateNodeSchema({ kind: "CoreAccount", name: "Account", namespace: "Core" }),
  generateNodeSchema({ kind: "TestPlatform", name: "Platform", namespace: "Test" }),
  generateNodeSchema({ kind: "TestTag", name: "Tag", namespace: "Test" }),
];

interface EditedNode {
  id: string;
  kind: string;
  nameAttribute: string;
  name: string;
}

const EDITED_PROFILE: EditedNode = {
  id: "profile-1",
  kind: "ProfileTestDevice",
  nameAttribute: "profile_name",
  name: "edge-profile",
};

const EDITED_TEMPLATE: EditedNode = {
  id: "template-1",
  kind: "TemplateTestDevice",
  nameAttribute: "template_name",
  name: "edge-template",
};

interface EditedNodeParams {
  descriptionLineageMetadata?: Partial<LineageMetadata>;
  targetFields?: TargetLineageMetadata["fields"];
}

const editedNode = (
  { id, kind, nameAttribute, name }: EditedNode,
  { descriptionLineageMetadata, targetFields = {} }: EditedNodeParams
): ObjectForEditing => ({
  objectDetails: {
    id,
    display_label: name,
    __typename: kind,
    [nameAttribute]: generateNodeAttributeWithMetadata({ value: name }),
    description: generateNodeAttributeWithMetadata({
      value: "Edge router",
      ...descriptionLineageMetadata,
    }),
  },
  objectLineageMetadata: { ownership: null, sources: NO_SOURCE },
  targetLineageMetadata: {
    object: { ownership: { status: "not-set" }, sources: NO_SOURCE },
    fields: targetFields,
  },
  profiles: [],
});

const editedProfile = (params: EditedNodeParams) => editedNode(EDITED_PROFILE, params);
const editedTemplate = (params: EditedNodeParams) => editedNode(EDITED_TEMPLATE, params);

const renderEditForm = ({ id, kind }: EditedNode) =>
  render(<ObjectEdit objectKind={kind} objectId={id} closeDrawer={vi.fn()} />);

const renderProfileEditForm = () => renderEditForm(EDITED_PROFILE);
const renderTemplateEditForm = () => renderEditForm(EDITED_TEMPLATE);

type Component = Awaited<ReturnType<typeof render>>;

const metadataButtonOf = (component: Component, fieldName: string) =>
  component.getByTestId(`field-metadata-${fieldName}`);

const pickerOf = (component: Component, name: string) =>
  component.getByRole("button", { name, exact: true });

const pick = async (component: Component, pickerName: string, option: string) => {
  await pickerOf(component, pickerName).click();
  await component.getByRole("option", { name: option, exact: true }).click();
  await userEvent.keyboard("{Escape}");
  // The next list offers the same names, so the closing one must be gone before it opens.
  await waitUntilListCloses(component);
};

const waitUntilListCloses = (component: Component) =>
  expect.element(component.getByRole("listbox")).not.toBeInTheDocument();

const optionNamesOf = (component: Component) =>
  component
    .getByRole("option")
    .elements()
    .map((option) => option.textContent);

const shownGroupsOf = (component: Component, fieldName: string) =>
  [
    ...metadataButtonOf(component, fieldName)
      .element()
      .querySelectorAll("[data-lineage-metadata-scope]"),
  ].map((segment) => segment.getAttribute("data-lineage-metadata-scope"));

const targetMarkersOf = (component: Component, fieldName: string, scope: string) =>
  metadataButtonOf(component, fieldName)
    .element()
    .querySelectorAll(`[data-lineage-metadata-scope="${scope}"] .lucide-arrow-right`);

const isBefore = (first: Element, second: Element) => {
  const elementsInOrder = [...document.querySelectorAll("*")];
  return elementsInOrder.indexOf(first) < elementsInOrder.indexOf(second);
};

const unmountFormsBeforeClearingTheirSchemas = async () => {
  await cleanup();
  store.set(nodeSchemasAtom, []);
  store.set(profileSchemasAtom, []);
  store.set(templateSchemasAtom, []);
};

const sentCreate = () => vi.mocked(createObject).mock.calls[0]?.[0].data;
const sentUpdate = () => vi.mocked(updateObject).mock.calls[0]?.[0].data;

describe("a field's own metadata and the metadata it gives in the profile and template forms", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [...otherSchemas, deviceSchema, interfaceSchema]);
    store.set(profileSchemasAtom, [profileSchema]);
    store.set(templateSchemasAtom, [templateSchema, componentTemplateSchema]);
    store.set(genericSchemasAtom, []);
    vi.mocked(createObject).mockResolvedValue({ id: "profile-1", __typename: "ProfileTestDevice" });
    vi.mocked(updateObject).mockResolvedValue({ id: "profile-1", __typename: "ProfileTestDevice" });
    vi.mocked(getNumberPools).mockResolvedValue([]);
    vi.mocked(getProfiles).mockResolvedValue([]);
    vi.mocked(getRelationships).mockImplementation(async ({ peer }) =>
      peer === "LineageSource" ? [CRM, EDGE_PROFILE] : [NETOPS, ARCHITECTURE]
    );
  });

  afterEach(async () => {
    await unmountFormsBeforeClearingTheirSchemas();
    vi.resetAllMocks();
  });

  describe("the scopes of a field", () => {
    test("an open field of a profile lists its own owners and sources, then the ones it gives to its objects", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);

      // WHEN
      await metadataButtonOf(component, "description").click();

      // THEN
      await expect.element(pickerOf(component, "Target sources")).toBeVisible();
      const inOrder = [
        pickerOf(component, "Profile owners").element(),
        pickerOf(component, "Profile sources").element(),
        component.getByRole("separator").element(),
        pickerOf(component, "Target owners").element(),
        pickerOf(component, "Target sources").element(),
      ];
      expect(
        inOrder.every((element, index) => index === 0 || isBefore(inOrder[index - 1]!, element))
      ).toBe(true);
      expect(pickerOf(component, "Owners").query()).toBeNull();
      expect(pickerOf(component, "Sources").query()).toBeNull();
    });

    test("an open field of a template names its own owners and sources after the template", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="TemplateTestDevice" />);

      // WHEN
      await metadataButtonOf(component, "description").click();

      // THEN
      await expect.element(pickerOf(component, "Template owners")).toBeVisible();
      await expect.element(pickerOf(component, "Template sources")).toBeVisible();
      await expect.element(pickerOf(component, "Target owners")).toBeVisible();
      await expect.element(pickerOf(component, "Target sources")).toBeVisible();
    });

    test("a profile's field that it does not set on its objects lists only its own owners and sources", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);

      // WHEN
      await metadataButtonOf(component, "member_of_groups").click();

      // THEN
      await expect.element(pickerOf(component, "Profile owners")).toBeVisible();
      await expect.element(pickerOf(component, "Profile sources")).toBeVisible();
      expect(pickerOf(component, "Target owners").query()).toBeNull();
      expect(component.getByRole("separator").query()).toBeNull();
      await expect
        .element(metadataButtonOf(component, "member_of_groups"))
        .toHaveAccessibleDescription("Member of groups. Profile: same owner as profile");
    });

    test("a template's parent relationship lists only its own owners and sources", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="TemplateTestInterface" />);

      // WHEN
      await metadataButtonOf(component, "device").click();

      // THEN
      await expect.element(pickerOf(component, "Template owners")).toBeVisible();
      await expect.element(pickerOf(component, "Template sources")).toBeVisible();
      expect(pickerOf(component, "Target owners").query()).toBeNull();
    });

    test.each([
      { fieldName: "platform", cardinality: "one" },
      { fieldName: "tags", cardinality: "many" },
    ])("a relationship of cardinality $cardinality lists both scopes", async ({ fieldName }) => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);

      // WHEN
      await metadataButtonOf(component, fieldName).click();

      // THEN
      await expect.element(pickerOf(component, "Profile owners")).toBeVisible();
      await expect.element(pickerOf(component, "Profile sources")).toBeVisible();
      await expect.element(pickerOf(component, "Target owners")).toBeVisible();
      await expect.element(pickerOf(component, "Target sources")).toBeVisible();
    });

    test("a template's field that can take its value from a pool lists both scopes under its tabs", async () => {
      // GIVEN
      const addressRelationship = generateRelationshipSchema({
        name: "address",
        label: "Address",
        peer: "TestIPAddress",
        kind: "Attribute",
        cardinality: "one",
        optional: true,
      });
      store.set(nodeSchemasAtom, [
        ...otherSchemas,
        generateNodeSchema({
          kind: "TestIPAddress",
          name: "IPAddress",
          namespace: "Test",
          inherit_from: ["BuiltinIPAddress"],
        }),
        generateNodeSchema({ ...deviceSchema, relationships: [addressRelationship] }),
      ]);
      store.set(templateSchemasAtom, [
        generateTemplateSchema({ ...templateSchema, relationships: [addressRelationship] }),
      ]);
      const component = await render(<ObjectForm kind="TemplateTestDevice" />);

      // WHEN
      await metadataButtonOf(component, "address").click();

      // THEN
      await expect.element(pickerOf(component, "Template owners")).toBeVisible();
      await expect.element(pickerOf(component, "Target owners")).toBeVisible();
      expect(
        isBefore(
          component.getByRole("tablist").element(),
          pickerOf(component, "Template owners").element()
        )
      ).toBe(true);
    });

    test("a field of a plain object keeps one scope, named Owners and Sources", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="TestDevice" />);

      // WHEN
      await metadataButtonOf(component, "description").click();

      // THEN
      await expect.element(pickerOf(component, "Owners")).toBeVisible();
      await expect.element(pickerOf(component, "Sources")).toBeVisible();
      expect(pickerOf(component, "Profile owners").query()).toBeNull();
      expect(pickerOf(component, "Target owners").query()).toBeNull();
      expect(component.getByRole("separator").query()).toBeNull();
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAccessibleDescription("Description: inherited owners");
    });
  });

  describe("the choices of each scope", () => {
    test("a profile field's own owners are the same as the profile's, no owner, or picked owners", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);
      await metadataButtonOf(component, "description").click();

      // WHEN
      await pickerOf(component, "Profile owners").click();

      // THEN
      await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
      expect(optionNamesOf(component)).toEqual([
        "Same owner as profile",
        "No owner",
        "NetOps",
        "Architecture",
      ]);
    });

    test("a template field's own owners are the same as the template's, no owner, or picked owners", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="TemplateTestDevice" />);
      await metadataButtonOf(component, "description").click();

      // WHEN
      await pickerOf(component, "Template owners").click();

      // THEN
      await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
      expect(optionNamesOf(component)).toEqual([
        "Same owner as template",
        "No owner",
        "NetOps",
        "Architecture",
      ]);
    });

    test("the owners a profile gives to a field are the same as the object's, no owner, or picked owners", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);
      await metadataButtonOf(component, "description").click();

      // WHEN
      await pickerOf(component, "Target owners").click();

      // THEN
      await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
      expect(optionNamesOf(component)).toEqual([
        "Same owner as object",
        "No owner",
        "NetOps",
        "Architecture",
      ]);
    });

    test.each([
      { kind: "ProfileTestDevice", pickerName: "Profile sources" },
      { kind: "ProfileTestDevice", pickerName: "Target sources" },
      { kind: "TemplateTestDevice", pickerName: "Template sources" },
      { kind: "TemplateTestDevice", pickerName: "Target sources" },
    ])(
      "the $pickerName of a field of $kind leave out profiles, which Infrahub refuses there",
      async ({ kind, pickerName }) => {
        // GIVEN
        const component = await render(<ObjectForm kind={kind} />);
        await metadataButtonOf(component, "description").click();

        // WHEN
        await pickerOf(component, pickerName).click();

        // THEN
        await expect
          .element(component.getByRole("option", { name: "CRM Synchronization" }))
          .toBeVisible();
        expect(component.getByRole("option", { name: "Edge profile" }).query()).toBeNull();
      }
    );

    test("a field with no source in either scope shows No source for both", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);

      // WHEN
      await metadataButtonOf(component, "description").click();

      // THEN
      await expect
        .element(pickerOf(component, "Profile sources"))
        .toHaveAccessibleDescription("No source");
      await expect
        .element(pickerOf(component, "Target sources"))
        .toHaveAccessibleDescription("No source");
    });
  });

  describe("the metadata button of a field", () => {
    test("a new profile's field says what each scope does while nothing is set", async () => {
      // WHEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);

      // THEN
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAccessibleDescription(
          "Description. Profile: same owner as profile. Target: same owner as object"
        );
      expect(shownGroupsOf(component, "description")).toEqual(["own"]);
    });

    test("a field with only its own owners counts them and shows nothing for what it gives", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);
      await metadataButtonOf(component, "description").click();

      // WHEN
      await pick(component, "Profile owners", "NetOps");

      // THEN
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAccessibleDescription(
          "Description. Profile: 1 owner, changed. Target: same owner as object"
        );
      expect(shownGroupsOf(component, "description")).toEqual(["own"]);
    });

    test("a field that only gives owners shows them apart, marked as given", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);
      await metadataButtonOf(component, "description").click();

      // WHEN
      await pick(component, "Target owners", "No owner");

      // THEN
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAccessibleDescription(
          "Description. Profile: same owner as profile. Target: no owner, changed"
        );
      expect(shownGroupsOf(component, "description")).toEqual(["target"]);
    });

    test("a field with both scopes set shows its own first, then what it gives", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);
      await metadataButtonOf(component, "description").click();
      await pick(component, "Profile sources", "CRM Synchronization");

      // WHEN
      await pick(component, "Target owners", "Architecture");

      // THEN
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAccessibleDescription(
          "Description. Profile: same owner as profile, 1 source, changed. Target: 1 owner, changed"
        );
      expect(shownGroupsOf(component, "description")).toEqual(["own", "target"]);
      expect(targetMarkersOf(component, "description", "own")).toHaveLength(0);
      expect(targetMarkersOf(component, "description", "target")).toHaveLength(1);
    });

    test("the tooltip names each scope above its owners and sources", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue(
        editedProfile({
          descriptionLineageMetadata: { ownership: ownOwners(NETOPS) },
          targetFields: {
            description: {
              ownership: { status: "no-owner", origin: { from: "self" } },
              sources: { nodes: [CRM], deletedIds: [] },
            },
          },
        })
      );
      const component = await renderProfileEditForm();
      await initPointerTracking(component.locator);

      // WHEN
      await metadataButtonOf(component, "description").hover();

      // THEN
      await expect
        .element(component.getByRole("tooltip"))
        .toHaveTextContent(
          "ProfileOwnersNetOpsSourcesNoneTargetOwnersNoneSourcesCRM Synchronization"
        );
    });

    test("an open field with both scopes closes while the form cannot save metadata", async () => {
      // GIVEN
      const component = await render(
        <ObjectForm
          kind="ProfileTestDevice"
          metadataDisabledReason={(values) =>
            values.description?.value === "pooled" ? "Taken from a pool" : undefined
          }
        />
      );
      await metadataButtonOf(component, "description").click();
      await expect.element(pickerOf(component, "Target owners")).toBeVisible();

      // WHEN
      await component.getByRole("textbox", { name: "Description" }).fill("pooled");

      // THEN
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAttribute("aria-expanded", "false");
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAttribute("aria-disabled", "true");
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAccessibleDescription(
          "Description. Profile: same owner as profile. Target: same owner as object. Taken from a pool"
        );
    });
  });

  describe("creating a profile or a template", () => {
    test("a field's own owners and sources go on the field, with no node metadata", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);
      await component.getByLabelText("Profile Name").fill("edge-profile");
      await component.getByRole("textbox", { name: "Description" }).fill("Edge router");
      await metadataButtonOf(component, "description").click();
      await pick(component, "Profile owners", "NetOps");
      await pick(component, "Profile sources", "CRM Synchronization");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect.poll(sentCreate).toEqual({
        profile_name: { value: "edge-profile" },
        description: {
          value: "Edge router",
          owners: [{ id: "group-netops" }],
          sources: [{ id: "account-crm" }],
        },
      });
    });

    test("what a field gives goes in the node metadata, with nothing on the field but its value", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);
      await component.getByLabelText("Profile Name").fill("edge-profile");
      await component.getByRole("textbox", { name: "Description" }).fill("Edge router");
      await metadataButtonOf(component, "description").click();
      await pick(component, "Target owners", "NetOps");
      await pick(component, "Target sources", "CRM Synchronization");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect.poll(sentCreate).toEqual({
        profile_name: { value: "edge-profile" },
        description: { value: "Edge router" },
        node_metadata: {
          target_field_owners: [{ field: "description", owners: [{ id: "group-netops" }] }],
          target_field_sources: [{ field: "description", sources: [{ id: "account-crm" }] }],
        },
      });
    });

    test("both scopes of a field are sent apart when both are set", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="TemplateTestDevice" />);
      await component.getByLabelText("Template Name").fill("edge-template");
      await metadataButtonOf(component, "description").click();
      await pick(component, "Template owners", "Architecture");
      await pick(component, "Target owners", "NetOps");
      await pick(component, "Target sources", "CRM Synchronization");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect.poll(sentCreate).toEqual({
        template_name: { value: "edge-template" },
        description: { owners: [{ id: "group-architecture" }] },
        node_metadata: {
          target_field_owners: [{ field: "description", owners: [{ id: "group-netops" }] }],
          target_field_sources: [{ field: "description", sources: [{ id: "account-crm" }] }],
        },
      });
    });

    test("no owner on a field is sent as an empty list, apart from no owner given to that field", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);
      await component.getByLabelText("Profile Name").fill("edge-profile");
      await metadataButtonOf(component, "description").click();
      await pick(component, "Profile owners", "No owner");
      await metadataButtonOf(component, "description").click();
      await metadataButtonOf(component, "platform").click();
      await pick(component, "Target owners", "No owner");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect.poll(sentCreate).toEqual({
        profile_name: { value: "edge-profile" },
        description: { owners: [] },
        node_metadata: { target_field_owners: [{ field: "platform", owners: [] }] },
      });
    });

    test("a field left as it started sends neither scope", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);
      await component.getByLabelText("Profile Name").fill("edge-profile");
      await metadataButtonOf(component, "description").click();
      await pick(component, "Profile owners", "NetOps");
      await pick(component, "Profile owners", "Same owner as profile");
      await pick(component, "Target owners", "No owner");
      await pick(component, "Target owners", "Same owner as object");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect.poll(sentCreate).toEqual({ profile_name: { value: "edge-profile" } });
    });

    test("a relationship without peers sends both scopes for one peer and for many peers", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);
      await component.getByLabelText("Profile Name").fill("edge-profile");
      await metadataButtonOf(component, "platform").click();
      await pick(component, "Profile owners", "NetOps");
      await pick(component, "Target owners", "Architecture");
      await metadataButtonOf(component, "platform").click();
      await metadataButtonOf(component, "tags").click();
      await pick(component, "Profile owners", "No owner");
      await pick(component, "Target sources", "CRM Synchronization");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect.poll(sentCreate).toEqual({
        profile_name: { value: "edge-profile" },
        platform: { owners: [{ id: "group-netops" }] },
        tags: { owners: [] },
        node_metadata: {
          target_field_owners: [{ field: "platform", owners: [{ id: "group-architecture" }] }],
          target_field_sources: [{ field: "tags", sources: [{ id: "account-crm" }] }],
        },
      });
    });

    test("a field the profile does not set on its objects sends its own owners on the field", async () => {
      // GIVEN
      const component = await render(<ObjectForm kind="ProfileTestDevice" />);
      await component.getByLabelText("Profile Name").fill("edge-profile");
      await metadataButtonOf(component, "member_of_groups").click();
      await pick(component, "Profile owners", "NetOps");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect.poll(sentCreate).toEqual({
        profile_name: { value: "edge-profile" },
        member_of_groups: { owners: [{ id: "group-netops" }] },
      });
    });
  });

  describe("editing a profile", () => {
    test("a field starts from its own owners and sources and from the ones it gives", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue(
        editedProfile({
          descriptionLineageMetadata: {
            ownership: ownOwners(NETOPS),
            sources: { nodes: [CRM], deletedIds: [] },
          },
          targetFields: {
            description: {
              ownership: { status: "no-owner", origin: { from: "self" } },
              sources: NO_SOURCE,
            },
          },
        })
      );

      // WHEN
      const component = await renderProfileEditForm();

      // THEN
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAccessibleDescription("Description. Profile: 1 owner, 1 source. Target: no owner");
      expect(shownGroupsOf(component, "description")).toEqual(["own", "target"]);
    });

    test("a field that takes the profile's owners counts them as inherited", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue(
        editedProfile({
          descriptionLineageMetadata: {
            ownership: {
              status: "has-owners",
              origin: { from: "object" },
              owners: { nodes: [NETOPS, ARCHITECTURE], deletedIds: [] },
            },
          },
        })
      );
      const component = await renderProfileEditForm();

      // WHEN
      await metadataButtonOf(component, "description").click();

      // THEN
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAccessibleDescription(
          "Description. Profile: 2 inherited owners. Target: same owner as object"
        );
      await expect
        .element(pickerOf(component, "Profile owners"))
        .toHaveAccessibleDescription("Same owner as profile");
    });

    test("a field's own owners set back to the profile's owners stay shown in its metadata button as a change", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue(
        editedProfile({
          descriptionLineageMetadata: { ownership: ownOwners(NETOPS) },
          targetFields: {
            description: { ownership: ownOwners(ARCHITECTURE), sources: NO_SOURCE },
          },
        })
      );
      const component = await renderProfileEditForm();
      await metadataButtonOf(component, "description").click();

      // WHEN
      await pick(component, "Profile owners", "Same owner as profile");

      // THEN
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAccessibleDescription(
          "Description. Profile: same owner as profile, changed. Target: 1 owner"
        );
      expect(shownGroupsOf(component, "description")).toEqual(["own", "target"]);
    });

    test("changing a field's own owners does not send what the profile gives to that field", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue(
        editedProfile({
          descriptionLineageMetadata: { ownership: ownOwners(NETOPS) },
          targetFields: {
            description: {
              ownership: ownOwners(ARCHITECTURE),
              sources: { nodes: [CRM], deletedIds: [] },
            },
          },
        })
      );
      const component = await renderProfileEditForm();
      await metadataButtonOf(component, "description").click();
      await pick(component, "Profile owners", "No owner");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect.poll(sentUpdate).toEqual({ id: "profile-1", description: { owners: [] } });
    });

    test("the field can receive sources while target ownership is read-only", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue({
        metadataPermissions: {
          owners: { isAllowed: false, message: "Cannot transfer ownership" },
          sources: { isAllowed: true },
        },
        ...editedProfile({
          descriptionLineageMetadata: { ownership: ownOwners(NETOPS) },
          targetFields: {
            description: { ownership: ownOwners(ARCHITECTURE), sources: NO_SOURCE },
          },
        }),
      });
      const component = await renderProfileEditForm();
      await metadataButtonOf(component, "description").click();
      await expect.element(pickerOf(component, "Profile owners")).toBeVisible();
      await expect.element(pickerOf(component, "Target owners")).not.toBeInTheDocument();
      await expect.element(component.getByText("Cannot transfer ownership")).toBeVisible();
      await pick(component, "Target sources", "CRM Synchronization");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect.poll(sentUpdate).toEqual({
        id: "profile-1",
        node_metadata: {
          target_field_sources: [{ field: "description", sources: [{ id: "account-crm" }] }],
        },
      });
    });

    test("clearing a field's own owners and sources sends null owners and an empty source list", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue(
        editedProfile({
          descriptionLineageMetadata: {
            ownership: ownOwners(NETOPS),
            sources: { nodes: [CRM], deletedIds: [] },
          },
        })
      );
      const component = await renderProfileEditForm();
      await metadataButtonOf(component, "description").click();
      await pick(component, "Profile owners", "Same owner as profile");
      await pick(component, "Profile sources", "CRM Synchronization");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect
        .poll(sentUpdate)
        .toEqual({ id: "profile-1", description: { owners: null, sources: [] } });
    });

    test("clearing what the profile gives to a field sends null owners and an empty source list for that field", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue(
        editedProfile({
          descriptionLineageMetadata: { ownership: ownOwners(NETOPS) },
          targetFields: {
            description: {
              ownership: ownOwners(ARCHITECTURE),
              sources: { nodes: [CRM], deletedIds: [] },
            },
          },
        })
      );
      const component = await renderProfileEditForm();
      await metadataButtonOf(component, "description").click();
      await pick(component, "Target owners", "Same owner as object");
      await pick(component, "Target sources", "CRM Synchronization");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect.poll(sentUpdate).toEqual({
        id: "profile-1",
        node_metadata: {
          target_field_owners: [{ field: "description", owners: null }],
          target_field_sources: [{ field: "description", sources: [] }],
        },
      });
    });

    test("changing a field's value keeps both scopes unsent", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue(
        editedProfile({
          descriptionLineageMetadata: { ownership: ownOwners(NETOPS) },
          targetFields: {
            description: { ownership: ownOwners(ARCHITECTURE), sources: NO_SOURCE },
          },
        })
      );
      const component = await renderProfileEditForm();
      await component.getByRole("textbox", { name: "Description" }).fill("Core router");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect
        .poll(sentUpdate)
        .toEqual({ id: "profile-1", description: { value: "Core router" } });
    });
  });

  describe("editing a template", () => {
    test("a field starts from its own owners and sources and from the ones it gives", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue(
        editedTemplate({
          descriptionLineageMetadata: {
            ownership: ownOwners(NETOPS),
            sources: { nodes: [CRM], deletedIds: [] },
          },
          targetFields: {
            description: {
              ownership: { status: "no-owner", origin: { from: "self" } },
              sources: NO_SOURCE,
            },
          },
        })
      );

      // WHEN
      const component = await renderTemplateEditForm();

      // THEN
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAccessibleDescription("Description. Template: 1 owner, 1 source. Target: no owner");
      expect(shownGroupsOf(component, "description")).toEqual(["own", "target"]);
    });

    test("a field that takes the template's owners counts them as inherited", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue(
        editedTemplate({
          descriptionLineageMetadata: {
            ownership: {
              status: "has-owners",
              origin: { from: "object" },
              owners: { nodes: [NETOPS, ARCHITECTURE], deletedIds: [] },
            },
          },
        })
      );
      const component = await renderTemplateEditForm();

      // WHEN
      await metadataButtonOf(component, "description").click();

      // THEN
      await expect
        .element(metadataButtonOf(component, "description"))
        .toHaveAccessibleDescription(
          "Description. Template: 2 inherited owners. Target: same owner as object"
        );
      await expect
        .element(pickerOf(component, "Template owners"))
        .toHaveAccessibleDescription("Same owner as template");
    });

    test("changing both scopes of a field sends the own owners on the field and the given ones in the node metadata", async () => {
      // GIVEN
      vi.mocked(getObjectForEditing).mockResolvedValue(
        editedTemplate({
          descriptionLineageMetadata: { ownership: ownOwners(NETOPS) },
          targetFields: {
            description: {
              ownership: ownOwners(ARCHITECTURE),
              sources: { nodes: [CRM], deletedIds: [] },
            },
          },
        })
      );
      const component = await renderTemplateEditForm();
      await metadataButtonOf(component, "description").click();
      await pick(component, "Template owners", "No owner");
      await pick(component, "Target sources", "CRM Synchronization");

      // WHEN
      await component.getByRole("button", { name: "Save" }).click();

      // THEN
      await expect.poll(sentUpdate).toEqual({
        id: "template-1",
        description: { owners: [] },
        node_metadata: { target_field_sources: [{ field: "description", sources: [] }] },
      });
    });
  });
});
