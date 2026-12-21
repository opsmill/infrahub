import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import ObjectForm from "@/shared/components/form/object-form";
import { store } from "@/shared/stores";

import type { TargetLineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";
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

import { render } from "../../../../../../tests/components/render";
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

const owner = (id: string, display_label: string) =>
  generateRelationshipNode({ id, display_label, __typename: "CoreAccountGroup" });

const NETOPS = owner("group-netops", "NetOps");
const ARCHITECTURE = owner("group-architecture", "Architecture");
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

const NO_SOURCE = { nodes: [], deletedIds: [] };

const descriptionAttribute = generateAttributeSchema({
  name: "description",
  label: "Description",
  optional: true,
  order_weight: 3000,
});

const groupsRelationship = generateRelationshipSchema({
  name: "member_of_groups",
  label: "Member of groups",
  peer: "CoreGroup",
  kind: "Group",
  cardinality: "many",
});

const deviceSchema = generateNodeSchema({
  kind: "TestDevice",
  name: "Device",
  label: "Device",
  namespace: "Test",
  attributes: [descriptionAttribute],
  relationships: [groupsRelationship],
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
  relationships: [groupsRelationship],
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

const lineageSchemas = [
  generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
  generateNodeSchema({ kind: "CoreAccount", name: "Account", namespace: "Core" }),
];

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

const editedProfile = (lineage: Partial<ObjectForEditing>): ObjectForEditing => ({
  objectDetails: {
    id: "profile-1",
    display_label: "edge-profile",
    __typename: "ProfileTestDevice",
    profile_name: generateNodeAttributeWithMetadata({ value: "edge-profile" }),
    description: generateNodeAttributeWithMetadata({ value: "Edge router" }),
  },
  objectLineageMetadata: { ownership: null, sources: NO_SOURCE },
  targetLineageMetadata: {
    object: { ownership: { status: "not-set" }, sources: NO_SOURCE },
    fields: {},
  },
  profiles: [],
  ...lineage,
});

const renderProfileEditForm = () =>
  render(<ObjectEdit objectKind="ProfileTestDevice" objectId="profile-1" closeDrawer={vi.fn()} />);

type Component = Awaited<ReturnType<typeof render>>;

const objectMetadataButtonOf = (component: Component) => component.getByTestId("object-metadata");
const targetMetadataButtonOf = (component: Component) => component.getByTestId("target-metadata");
const descriptionMetadataButtonOf = (component: Component) =>
  component.getByTestId("field-metadata-description");

const isBefore = (first: Element, second: Element) => {
  const elementsInOrder = [...document.querySelectorAll("*")];
  return elementsInOrder.indexOf(first) < elementsInOrder.indexOf(second);
};

const pickOwner = async (component: Component, option: string, pickerName = "Owners") => {
  await component.getByRole("button", { name: pickerName, exact: true }).click();
  await component.getByRole("option", { name: option }).click();
  await userEvent.keyboard("{Escape}");
};

const pickSource = async (component: Component, option: string, pickerName = "Sources") => {
  await component.getByRole("button", { name: pickerName, exact: true }).click();
  await component.getByRole("option", { name: option }).click();
  await userEvent.keyboard("{Escape}");
};

const optionNamesOf = (component: Component) =>
  component
    .getByRole("option")
    .elements()
    .map((option) => option.textContent);

describe("metadata in the profile and template forms", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [...lineageSchemas, deviceSchema, interfaceSchema]);
    store.set(profileSchemasAtom, [profileSchema]);
    store.set(templateSchemasAtom, [templateSchema]);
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
    // The form throws when its schema is missing, so it must be unmounted before the schemas are cleared.
    await cleanup();
    store.set(nodeSchemasAtom, []);
    store.set(profileSchemasAtom, []);
    store.set(templateSchemasAtom, []);
    vi.resetAllMocks();
  });

  test("a profile form shows its own metadata with its name, then what it gives to its objects, then to each field", async () => {
    // WHEN
    const component = await render(<ObjectForm kind="ProfileTestDevice" />);

    // THEN
    await expect
      .element(objectMetadataButtonOf(component))
      .toHaveAccessibleDescription("Profile metadata: no owner");
    await expect
      .element(targetMetadataButtonOf(component))
      .toHaveAccessibleDescription("Device metadata: same owner as object");
    await expect
      .element(descriptionMetadataButtonOf(component))
      .toHaveAccessibleDescription(
        "Description. Profile: same owner as profile. Target: same owner as object"
      );
    expect(document.querySelector('[data-testid="field-metadata-profile_name"]')).toBeNull();
    expect(document.querySelector('[data-testid="field-metadata-profile_priority"]')).toBeNull();
    const inOrder = [
      component.getByLabelText("Priority", { exact: true }).element(),
      objectMetadataButtonOf(component).element(),
      targetMetadataButtonOf(component).element(),
      descriptionMetadataButtonOf(component).element(),
    ];
    expect(
      inOrder.every((element, index) => index === 0 || isBefore(inOrder[index - 1]!, element))
    ).toBe(true);
  });

  test("the profile card shows the name first and the priority under a short label, whatever the schema order", async () => {
    // GIVEN
    const [nameAttribute, priorityAttribute, ...otherAttributes] = profileSchema.attributes ?? [];
    store.set(profileSchemasAtom, [
      generateProfileSchema({
        ...profileSchema,
        attributes: [
          { ...priorityAttribute!, order_weight: 1000 },
          { ...nameAttribute!, order_weight: 2000 },
          ...otherAttributes,
        ],
      }),
    ]);

    // WHEN
    const component = await render(<ObjectForm kind="ProfileTestDevice" />);

    // THEN
    await expect.element(component.getByLabelText("Priority", { exact: true })).toBeVisible();
    expect(component.getByLabelText("Profile Priority").query()).toBeNull();
    expect(
      isBefore(
        component.getByLabelText("Profile Name").element(),
        component.getByLabelText("Priority", { exact: true }).element()
      )
    ).toBe(true);
  });

  test("a profile form greys out its own and given metadata while it cannot save them", async () => {
    // GIVEN
    const component = await render(
      <ObjectForm
        kind="ProfileTestDevice"
        metadataDisabledReason={(values) =>
          values.description?.value === "pooled" ? "Taken from a pool" : undefined
        }
      />
    );

    // WHEN
    await component.getByRole("textbox", { name: "Description" }).fill("pooled");

    // THEN
    await expect
      .element(objectMetadataButtonOf(component))
      .toHaveAttribute("aria-disabled", "true");
    await expect
      .element(targetMetadataButtonOf(component))
      .toHaveAttribute("aria-disabled", "true");
    await expect
      .element(descriptionMetadataButtonOf(component))
      .toHaveAttribute("aria-disabled", "true");
  });

  test("a template form names its own metadata after the template", async () => {
    // WHEN
    const component = await render(<ObjectForm kind="TemplateTestDevice" />);

    // THEN
    await expect
      .element(objectMetadataButtonOf(component))
      .toHaveAccessibleDescription("Template metadata: no owner");
    await expect
      .element(targetMetadataButtonOf(component))
      .toHaveAccessibleDescription("Device metadata: same owner as object");
    expect(document.querySelector('[data-testid="field-metadata-template_name"]')).toBeNull();
  });

  test("a component template's own owners do not offer an inherited choice, since a template takes no owners from its parent", async () => {
    // GIVEN
    store.set(templateSchemasAtom, [componentTemplateSchema]);
    const component = await render(<ObjectForm kind="TemplateTestInterface" />);
    await objectMetadataButtonOf(component).click();

    // WHEN
    await component.getByRole("button", { name: "Owners", exact: true }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    expect(optionNamesOf(component)).toEqual(["No owner", "NetOps", "Architecture"]);
    await expect
      .element(objectMetadataButtonOf(component))
      .toHaveAccessibleDescription("Template metadata: no owner");
  });

  test("a template gives metadata only to the fields it copies to its objects", async () => {
    // GIVEN
    store.set(templateSchemasAtom, [componentTemplateSchema]);

    // WHEN
    const component = await render(<ObjectForm kind="TemplateTestInterface" />);

    // THEN
    await expect
      .element(descriptionMetadataButtonOf(component))
      .toHaveAccessibleDescription(
        "Description. Template: same owner as template. Target: same owner as object"
      );
    await expect
      .element(component.getByTestId("field-metadata-device"))
      .toHaveAccessibleDescription("Device. Template: same owner as template");
  });

  test("a profile gives metadata only to the fields it sets on its objects", async () => {
    // WHEN
    const component = await render(<ObjectForm kind="ProfileTestDevice" />);

    // THEN
    await expect
      .element(descriptionMetadataButtonOf(component))
      .toHaveAccessibleDescription(
        "Description. Profile: same owner as profile. Target: same owner as object"
      );
    await expect
      .element(component.getByTestId("field-metadata-member_of_groups"))
      .toHaveAccessibleDescription("Member of groups. Profile: same owner as profile");
  });

  test("a profile's own sources leave out profiles, because no profile gives a profile its sources", async () => {
    // GIVEN
    const component = await render(<ObjectForm kind="ProfileTestDevice" />);
    await objectMetadataButtonOf(component).click();

    // WHEN
    await component.getByRole("button", { name: "Sources", exact: true }).click();

    // THEN
    await expect
      .element(component.getByRole("option", { name: "CRM Synchronization" }))
      .toBeVisible();
    expect(component.getByRole("option", { name: "Edge profile" }).query()).toBeNull();
  });

  test("the sources a profile gives leave out profiles", async () => {
    // GIVEN
    const component = await render(<ObjectForm kind="ProfileTestDevice" />);
    await targetMetadataButtonOf(component).click();

    // WHEN
    await component.getByRole("button", { name: "Sources", exact: true }).click();

    // THEN
    await expect
      .element(component.getByRole("option", { name: "CRM Synchronization" }))
      .toBeVisible();
    expect(component.getByRole("option", { name: "Edge profile" }).query()).toBeNull();
  });

  test("a template's own sources offer profiles, because a template can use profiles", async () => {
    // GIVEN
    const component = await render(<ObjectForm kind="TemplateTestDevice" />);
    await objectMetadataButtonOf(component).click();

    // WHEN
    await component.getByRole("button", { name: "Sources", exact: true }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "Edge profile" })).toBeVisible();
  });

  test("an edited profile starts from its own metadata and from what it gives", async () => {
    // GIVEN
    const targetLineageMetadata: TargetLineageMetadata = {
      object: {
        ownership: {
          status: "has-owners",
          origin: { from: "self" },
          owners: { nodes: [NETOPS, ARCHITECTURE], deletedIds: [] },
        },
        sources: { nodes: [CRM], deletedIds: [] },
      },
      fields: {
        description: {
          ownership: { status: "no-owner", origin: { from: "self" } },
          sources: NO_SOURCE,
        },
      },
    };
    vi.mocked(getObjectForEditing).mockResolvedValue(
      editedProfile({
        objectLineageMetadata: {
          ownership: {
            status: "has-owners",
            origin: { from: "self" },
            owners: { nodes: [ARCHITECTURE], deletedIds: [] },
          },
          sources: NO_SOURCE,
        },
        targetLineageMetadata,
      })
    );

    // WHEN
    const component = await renderProfileEditForm();

    // THEN
    await expect
      .element(objectMetadataButtonOf(component))
      .toHaveAccessibleDescription("Profile metadata: 1 owner");
    await expect
      .element(targetMetadataButtonOf(component))
      .toHaveAccessibleDescription("Device metadata: 2 owners, 1 source");
    await expect
      .element(descriptionMetadataButtonOf(component))
      .toHaveAccessibleDescription("Description. Profile: same owner as profile. Target: no owner");
  });

  test("the owners a profile gives to its objects are the same as the object's, no owner, or picked owners", async () => {
    // GIVEN
    const component = await render(<ObjectForm kind="ProfileTestDevice" />);
    await targetMetadataButtonOf(component).click();

    // WHEN
    await component.getByRole("button", { name: "Owners", exact: true }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    expect(optionNamesOf(component)).toEqual([
      "Same owner as object",
      "No owner",
      "NetOps",
      "Architecture",
    ]);
  });

  test("a profile's own owners offer only no owner, since nothing is above a profile", async () => {
    // GIVEN
    const component = await render(<ObjectForm kind="ProfileTestDevice" />);
    await objectMetadataButtonOf(component).click();

    // WHEN
    await component.getByRole("button", { name: "Owners", exact: true }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    expect(optionNamesOf(component)).toEqual(["No owner", "NetOps", "Architecture"]);
  });

  test("saving a new profile sends its own metadata and what it gives in its node metadata", async () => {
    // GIVEN
    const component = await render(<ObjectForm kind="ProfileTestDevice" />);
    await component.getByLabelText("Profile Name").fill("edge-profile");
    await objectMetadataButtonOf(component).click();
    await pickOwner(component, "Architecture");
    await objectMetadataButtonOf(component).click();
    await targetMetadataButtonOf(component).click();
    await pickOwner(component, "No owner");
    await targetMetadataButtonOf(component).click();
    await descriptionMetadataButtonOf(component).click();
    await pickOwner(component, "NetOps", "Target owners");
    await pickSource(component, "CRM Synchronization", "Target sources");
    await component.getByRole("textbox", { name: "Description" }).fill("Edge router");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => createObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          data: {
            profile_name: { value: "edge-profile" },
            description: { value: "Edge router" },
            node_metadata: {
              owners: [{ id: "group-architecture" }],
              target_owners: [],
              target_field_owners: [{ field: "description", owners: [{ id: "group-netops" }] }],
              target_field_sources: [{ field: "description", sources: [{ id: "account-crm" }] }],
            },
          },
        })
      );
  });

  test("saving a new profile that gives nothing sends no node metadata", async () => {
    // GIVEN
    const component = await render(<ObjectForm kind="ProfileTestDevice" />);
    await component.getByLabelText("Profile Name").fill("edge-profile");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => createObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({ data: { profile_name: { value: "edge-profile" } } })
      );
  });

  test("saving an edited profile sends only what it gives that changed, in its node metadata", async () => {
    // GIVEN
    vi.mocked(getObjectForEditing).mockResolvedValue(editedProfile({}));
    const component = await renderProfileEditForm();
    await targetMetadataButtonOf(component).click();
    await pickOwner(component, "No owner");
    await targetMetadataButtonOf(component).click();
    await descriptionMetadataButtonOf(component).click();
    await pickSource(component, "CRM Synchronization", "Target sources");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => updateObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          objectKind: "ProfileTestDevice",
          data: {
            id: "profile-1",
            node_metadata: {
              target_owners: [],
              target_field_sources: [{ field: "description", sources: [{ id: "account-crm" }] }],
            },
          },
        })
      );
  });

  test("saving an edited template does not send its unchanged name", async () => {
    // GIVEN
    vi.mocked(getObjectForEditing).mockResolvedValue({
      ...editedProfile({}),
      objectDetails: {
        id: "template-1",
        display_label: "edge-template",
        __typename: "TemplateTestDevice",
        template_name: generateNodeAttributeWithMetadata({ value: "edge-template" }),
      },
    });
    const component = await render(
      <ObjectEdit objectKind="TemplateTestDevice" objectId="template-1" closeDrawer={vi.fn()} />
    );
    await component.getByRole("textbox", { name: "Description" }).fill("Edge router");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => updateObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          objectKind: "TemplateTestDevice",
          data: { id: "template-1", description: { value: "Edge router" } },
        })
      );
  });
});
