import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { NodeForm } from "@/shared/components/form/node-form";
import { store } from "@/shared/stores";

import type {
  DataLineage,
  TargetLineage,
} from "@/entities/nodes/object/domain/model/node-metadata";
import { createObject } from "@/entities/nodes/object/domain/use-cases/create-object";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { getNumberPools } from "@/entities/resource-manager/domain/use-cases/get-number-pools";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import {
  generateNodeAttributeWithMetadata,
  generateRelationshipNode,
} from "../../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/domain/use-cases/create-object");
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

const NO_SOURCE = { nodes: [], deletedIds: [] };

const descriptionAttribute = generateAttributeSchema({
  name: "description",
  label: "Description",
  optional: true,
  order_weight: 3000,
});

const deviceSchema = generateNodeSchema({
  kind: "TestDevice",
  name: "Device",
  label: "Device",
  namespace: "Test",
  attributes: [descriptionAttribute],
  relationships: [],
});

const profileSchema = generateNodeSchema({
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
  relationships: [],
});

const templateSchema = generateNodeSchema({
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

type Component = Awaited<ReturnType<typeof render>>;

const ownChipOf = (component: Component) => component.getByTestId("object-metadata");
const targetChipOf = (component: Component) => component.getByTestId("target-metadata");
const descriptionChipOf = (component: Component) =>
  component.getByTestId("field-metadata-description");

const isBefore = (first: Element, second: Element) => {
  const elementsInOrder = [...document.querySelectorAll("*")];
  return elementsInOrder.indexOf(first) < elementsInOrder.indexOf(second);
};

const pickOwner = async (component: Component, option: string) => {
  await component.getByRole("button", { name: "Owners", exact: true }).click();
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
    store.set(nodeSchemasAtom, [...lineageSchemas, deviceSchema, profileSchema, templateSchema]);
    store.set(genericSchemasAtom, []);
    vi.mocked(createObject).mockResolvedValue({ id: "profile-1", __typename: "ProfileTestDevice" });
    vi.mocked(getNumberPools).mockResolvedValue([]);
    vi.mocked(getRelationships).mockImplementation(async ({ peer }) =>
      peer === "LineageSource" ? [CRM] : [NETOPS, ARCHITECTURE]
    );
  });

  afterEach(async () => {
    // The form throws when its schema is missing, so it must be unmounted before the schemas are cleared.
    await cleanup();
    store.set(nodeSchemasAtom, []);
    vi.resetAllMocks();
  });

  test("a profile form shows its own metadata with its name, then what it gives to its objects, then to each field", async () => {
    // WHEN
    const component = await render(<NodeForm schema={profileSchema} />);

    // THEN
    await expect
      .element(ownChipOf(component))
      .toHaveAccessibleDescription("Profile metadata: no owner");
    await expect
      .element(targetChipOf(component))
      .toHaveAccessibleDescription("Device metadata: same owner as object");
    await expect
      .element(descriptionChipOf(component))
      .toHaveAccessibleDescription("Description: same owner as object");
    expect(document.querySelector('[data-testid="field-metadata-profile_name"]')).toBeNull();
    expect(document.querySelector('[data-testid="field-metadata-profile_priority"]')).toBeNull();
    const inOrder = [
      component.getByLabelText("Priority", { exact: true }).element(),
      ownChipOf(component).element(),
      targetChipOf(component).element(),
      descriptionChipOf(component).element(),
    ];
    expect(
      inOrder.every((element, index) => index === 0 || isBefore(inOrder[index - 1]!, element))
    ).toBe(true);
  });

  test("the profile card shows the name first and the priority under a short label, whatever the schema order", async () => {
    // GIVEN
    const [nameAttribute, priorityAttribute, ...otherAttributes] = profileSchema.attributes ?? [];
    const schema = generateNodeSchema({
      ...profileSchema,
      attributes: [
        { ...priorityAttribute!, order_weight: 1000 },
        { ...nameAttribute!, order_weight: 2000 },
        ...otherAttributes,
      ],
    });

    // WHEN
    const component = await render(<NodeForm schema={schema} />);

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
      <NodeForm
        schema={profileSchema}
        metadataDisabledReason={(values) =>
          values.description?.value === "pooled" ? "Taken from a pool" : undefined
        }
      />
    );

    // WHEN
    await component.getByRole("textbox", { name: "Description" }).fill("pooled");

    // THEN
    await expect.element(ownChipOf(component)).toHaveAttribute("aria-disabled", "true");
    await expect.element(targetChipOf(component)).toHaveAttribute("aria-disabled", "true");
    await expect.element(descriptionChipOf(component)).toHaveAttribute("aria-disabled", "true");
  });

  test("a template form names its own metadata after the template", async () => {
    // WHEN
    const component = await render(<NodeForm schema={templateSchema} />);

    // THEN
    await expect
      .element(ownChipOf(component))
      .toHaveAccessibleDescription("Template metadata: no owner");
    await expect
      .element(targetChipOf(component))
      .toHaveAccessibleDescription("Device metadata: same owner as object");
    expect(document.querySelector('[data-testid="field-metadata-template_name"]')).toBeNull();
  });

  test("a template with a parent template inherits its own owners from it", async () => {
    // GIVEN
    const componentTemplateSchema = generateNodeSchema({
      ...templateSchema,
      kind: "TemplateTestInterface",
      name: "TestInterface",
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

    // WHEN
    const component = await render(<NodeForm schema={componentTemplateSchema} />);

    // THEN
    await expect
      .element(ownChipOf(component))
      .toHaveAccessibleDescription("Template metadata: inherited owners");
  });

  test("an edited profile starts from its own metadata and from what it gives", async () => {
    // GIVEN
    const objectLineage: DataLineage = {
      ownership: {
        status: "has-owners",
        origin: { from: "self" },
        owners: { nodes: [ARCHITECTURE], deletedIds: [] },
      },
      sources: NO_SOURCE,
    };
    const targetLineage: TargetLineage = {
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

    // WHEN
    const component = await render(
      <NodeForm
        schema={profileSchema}
        currentObject={{}}
        currentObjectLineage={objectLineage}
        currentTargetLineage={targetLineage}
        isUpdate
        onSubmit={vi.fn()}
      />
    );

    // THEN
    await expect
      .element(ownChipOf(component))
      .toHaveAccessibleDescription("Profile metadata: 1 owner");
    await expect
      .element(targetChipOf(component))
      .toHaveAccessibleDescription("Device metadata: 2 owners, 1 source");
    await expect
      .element(descriptionChipOf(component))
      .toHaveAccessibleDescription("Description: no owner");
  });

  test("the owners a profile gives to its objects are the same as the object's, no owner, or picked owners", async () => {
    // GIVEN
    const component = await render(<NodeForm schema={profileSchema} />);
    await targetChipOf(component).click();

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
    const component = await render(<NodeForm schema={profileSchema} />);
    await ownChipOf(component).click();

    // WHEN
    await component.getByRole("button", { name: "Owners", exact: true }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    expect(optionNamesOf(component)).toEqual(["No owner", "NetOps", "Architecture"]);
  });

  test("saving a new profile sends its own metadata and what it gives in its node metadata", async () => {
    // GIVEN
    const component = await render(<NodeForm schema={profileSchema} />);
    await component.getByLabelText("Profile Name").fill("edge-profile");
    await ownChipOf(component).click();
    await pickOwner(component, "Architecture");
    await ownChipOf(component).click();
    await targetChipOf(component).click();
    await pickOwner(component, "No owner");
    await targetChipOf(component).click();
    await descriptionChipOf(component).click();
    await pickOwner(component, "NetOps");
    await component.getByRole("button", { name: "Sources", exact: true }).click();
    await component.getByRole("option", { name: "CRM Synchronization" }).click();
    await userEvent.keyboard("{Escape}");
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
    const component = await render(<NodeForm schema={profileSchema} />);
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

  test("saving an edited template gives the starting and changed metadata it gives to the caller", async () => {
    // GIVEN
    const onSubmit = vi.fn();
    const component = await render(
      <NodeForm
        schema={templateSchema}
        currentObject={{
          template_name: generateNodeAttributeWithMetadata({ value: "edge-template" }),
        }}
        currentObjectLineage={{ ownership: null, sources: NO_SOURCE }}
        currentTargetLineage={{
          object: { ownership: { status: "not-set" }, sources: NO_SOURCE },
          fields: {},
        }}
        isUpdate
        onSubmit={onSubmit}
      />
    );
    await targetChipOf(component).click();
    await pickOwner(component, "No owner");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => onSubmit)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          targetMetadata: {
            initial: { owners: { status: "not-set" }, sources: NO_SOURCE },
            submitted: { owners: { status: "no-owner" }, sources: NO_SOURCE },
          },
        })
      );
  });

  test("saving an edited template gives the caller the name it started from, so an unchanged name is not sent", async () => {
    // GIVEN
    const onSubmit = vi.fn();
    const component = await render(
      <NodeForm
        schema={templateSchema}
        currentObject={{
          template_name: generateNodeAttributeWithMetadata({ value: "edge-template" }),
        }}
        isUpdate
        onSubmit={onSubmit}
      />
    );
    await component.getByRole("textbox", { name: "Description" }).fill("Edge router");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => onSubmit)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          initialValues: expect.objectContaining({
            template_name: expect.objectContaining({ value: "edge-template" }),
          }),
        })
      );
  });
});
