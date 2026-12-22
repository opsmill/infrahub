import { useState } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { NodeForm } from "@/shared/components/form/node-form";
import { store } from "@/shared/stores";

import type { LineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";
import { createObject } from "@/entities/nodes/object/domain/use-cases/create-object";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { getNumberPools } from "@/entities/resource-manager/domain/use-cases/get-number-pools";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import { initPointerTracking } from "../../../../../../tests/components/utils";
import { generateRelationshipNode } from "../../../../../../tests/fake/node";
import { generateAttributeSchema, generateNodeSchema } from "../../../../../../tests/fake/schema";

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
const PROFILE_NODE = generateRelationshipNode({
  id: "profile-core",
  display_label: "core-router-profile",
  __typename: "ProfileTestDevice",
});

const deviceSchema = generateNodeSchema({
  kind: "TestDevice",
  name: "Device",
  label: "Device",
  namespace: "Test",
  attributes: [
    generateAttributeSchema({ name: "description", label: "Description", optional: true }),
  ],
  relationships: [],
});

const lineageSchemas = [
  generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
  generateNodeSchema({ kind: "CoreAccount", name: "Account", namespace: "Core" }),
  generateNodeSchema({ kind: "ProfileTestDevice", name: "TestDevice", namespace: "Profile" }),
];

const objectMetadataButtonOf = (component: Awaited<ReturnType<typeof render>>) =>
  component.getByTestId("object-metadata");

const isBefore = (first: Element, second: Element) => {
  const elementsInOrder = [...document.querySelectorAll("*")];
  return elementsInOrder.indexOf(first) < elementsInOrder.indexOf(second);
};

describe("ObjectMetadataEditor in the object form", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [...lineageSchemas, deviceSchema]);
    store.set(genericSchemasAtom, []);
    vi.mocked(createObject).mockResolvedValue({ id: "device-1", __typename: "TestDevice" });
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

  test("a new object's form starts with its metadata, which says owners are inherited", async () => {
    // WHEN
    const component = await render(<NodeForm schema={deviceSchema} />);

    // THEN
    await expect
      .element(objectMetadataButtonOf(component))
      .toHaveAccessibleDescription("Device metadata: inherited owners");
    expect(
      isBefore(
        objectMetadataButtonOf(component).element(),
        component.getByTestId("field-metadata-description").element()
      )
    ).toBe(true);
  });

  test("the label of the object metadata line opens its owners and sources", async () => {
    // GIVEN
    const component = await render(<NodeForm schema={deviceSchema} />);

    // WHEN
    await component.getByText("Device metadata", { exact: true }).click();

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Owners", exact: true }))
      .toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Sources", exact: true }))
      .toBeVisible();
  });

  test("an edited object counts its own owners and sources", async () => {
    // GIVEN
    const objectLineageMetadata: LineageMetadata = {
      ownership: {
        status: "has-owners",
        origin: { from: "self" },
        owners: { nodes: [NETOPS, ARCHITECTURE], deletedIds: [] },
      },
      sources: { nodes: [CRM], deletedIds: [] },
    };

    // WHEN
    const component = await render(
      <NodeForm
        schema={deviceSchema}
        currentObject={{}}
        currentObjectLineageMetadata={objectLineageMetadata}
        isUpdate
        onSubmit={vi.fn()}
      />
    );

    // THEN
    await expect
      .element(objectMetadataButtonOf(component))
      .toHaveAccessibleDescription("Device metadata: 2 owners, 1 source");
  });

  test("an edited object says where its inherited owners come from", async () => {
    // GIVEN
    const objectLineageMetadata: LineageMetadata = {
      ownership: {
        status: "has-owners",
        origin: { from: "profile", node: PROFILE_NODE },
        owners: { nodes: [NETOPS], deletedIds: [] },
      },
      sources: { nodes: [], deletedIds: [] },
    };
    const component = await render(
      <NodeForm
        schema={deviceSchema}
        currentObject={{}}
        currentObjectLineageMetadata={objectLineageMetadata}
        isUpdate
        onSubmit={vi.fn()}
      />
    );

    // WHEN
    await initPointerTracking(component.getByText("Description", { exact: true }));
    await objectMetadataButtonOf(component).hover();

    // THEN
    await expect
      .element(objectMetadataButtonOf(component))
      .toHaveAccessibleDescription("Device metadata: 1 inherited owner");
    await expect
      .element(component.getByRole("tooltip"))
      .toHaveTextContent("OwnersFrom core-router-profileNetOpsSourcesNone");
  });

  test("saving a new object sends its owners and sources", async () => {
    // GIVEN
    const component = await render(<NodeForm schema={deviceSchema} />);
    await objectMetadataButtonOf(component).click();
    await component.getByRole("button", { name: "Owners", exact: true }).click();
    await component.getByRole("option", { name: "NetOps" }).click();
    await userEvent.keyboard("{Escape}");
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
            node_metadata: {
              owners: [{ id: "group-netops" }],
              sources: [{ id: "account-crm" }],
            },
            description: { value: "Edge router" },
          },
        })
      );
  });

  test("applying a profile fills the field and preserves pending object and field metadata", async () => {
    const schema = {
      ...deviceSchema,
      attributes: [
        ...(deviceSchema.attributes ?? []),
        generateAttributeSchema({ name: "notes", label: "Notes", optional: true }),
      ],
    };
    function FormWithProfile() {
      const [applied, setApplied] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setApplied(true)}>
            Apply profile
          </button>
          <NodeForm
            schema={schema}
            profiles={
              applied
                ? [
                    {
                      ...PROFILE_NODE,
                      description: { value: "From profile" },
                      notes: { value: "Other default" },
                    },
                  ]
                : []
            }
          />
        </>
      );
    }
    const component = await render(<FormWithProfile />);
    await component.getByRole("textbox", { name: "Notes" }).fill("Manual notes");
    await objectMetadataButtonOf(component).click();
    await component.getByRole("button", { name: "Owners", exact: true }).click();
    await component.getByRole("option", { name: "NetOps" }).click();
    await userEvent.keyboard("{Escape}");
    await objectMetadataButtonOf(component).click();
    await component.getByTestId("field-metadata-description").click();
    await component.getByRole("button", { name: "Sources", exact: true }).click();
    await component.getByRole("option", { name: "CRM Synchronization" }).click();
    await userEvent.keyboard("{Escape}");
    await component.getByRole("button", { name: "Apply profile" }).click();
    await expect
      .element(component.getByRole("textbox", { name: "Description" }))
      .toHaveValue("From profile");
    await component.getByRole("button", { name: "Save" }).click();
    await expect
      .poll(() => createObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({
            notes: { value: "Manual notes" },
            node_metadata: { owners: [{ id: "group-netops" }] },
            description: { sources: [{ id: "account-crm" }] },
          }),
        })
      );
  });

  test("saving a new object without its own metadata sends none", async () => {
    // GIVEN
    const component = await render(<NodeForm schema={deviceSchema} />);
    await component.getByRole("textbox", { name: "Description" }).fill("Edge router");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => createObject)
      .toHaveBeenCalledWith(
        expect.objectContaining({ data: { description: { value: "Edge router" } } })
      );
  });

  test("saving an edited object gives the caller its initial and changed metadata apart from the field values", async () => {
    // GIVEN
    const onSubmit = vi.fn();
    const component = await render(
      <NodeForm
        schema={deviceSchema}
        currentObject={{}}
        currentObjectLineageMetadata={{ ownership: null, sources: { nodes: [], deletedIds: [] } }}
        isUpdate
        onSubmit={onSubmit}
      />
    );
    await objectMetadataButtonOf(component).click();
    await component.getByRole("button", { name: "Owners", exact: true }).click();
    await component.getByRole("option", { name: "No owner" }).click();
    await userEvent.keyboard("{Escape}");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => onSubmit)
      .toHaveBeenCalledWith(
        expect.objectContaining({
          initialValues: { description: expect.anything() },
          objectLineageMetadata: {
            initial: { owners: { status: "not-set" }, sources: { nodes: [], deletedIds: [] } },
            submitted: { owners: { status: "no-owner" }, sources: { nodes: [], deletedIds: [] } },
          },
        })
      );
  });

  test("a bulk edit form leaves the object metadata of the selected objects unchanged until it is set", async () => {
    // WHEN
    const component = await render(<NodeForm schema={deviceSchema} isBulkUpdate />);

    // THEN
    await expect
      .element(component.getByTestId("object-metadata"))
      .toHaveAccessibleDescription("Device metadata: owners left unchanged");
  });

  test("a form disables the object metadata and says why while it cannot save it", async () => {
    // GIVEN
    const component = await render(
      <NodeForm
        schema={deviceSchema}
        metadataDisabledReason={(values) =>
          values.description?.value === "pooled" ? "Taken from a pool" : undefined
        }
      />
    );
    await expect.element(objectMetadataButtonOf(component)).toBeVisible();

    // WHEN
    await component.getByRole("textbox", { name: "Description" }).fill("pooled");

    // THEN
    await expect
      .element(objectMetadataButtonOf(component))
      .toHaveAttribute("aria-disabled", "true");
    await expect
      .element(objectMetadataButtonOf(component))
      .toHaveAccessibleDescription("Device metadata: inherited owners. Taken from a pool");
    await expect.element(component.getByText("Device metadata", { exact: true })).toBeVisible();
  });
});
