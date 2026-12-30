import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { NodeForm } from "@/shared/components/form/node-form";
import { store } from "@/shared/stores";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { useGetNumberPools } from "@/entities/resource-manager/ui/queries/get-number-pools.query";
import type { NodeSchema } from "@/entities/schema/domain/model/schema";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import { generateNodeAttributeWithMetadata } from "../../../../tests/fake/node";
import { generateAttributeSchema, generateNodeSchema } from "../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/ui/queries/create-object.mutation", () => ({
  useCreateObjectMutation: vi.fn(),
}));
vi.mock("@/entities/resource-manager/ui/queries/get-number-pools.query", () => ({
  useGetNumberPools: vi.fn(),
}));
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");

const NETOPS: NodeCore = {
  id: "group-netops",
  display_label: "NetOps",
  __typename: "CoreAccountGroup",
};

const deviceSchema = (overrides: Partial<NodeSchema> = {}) =>
  generateNodeSchema({
    kind: "TestDevice",
    name: "Device",
    namespace: "Test",
    attributes: [
      generateAttributeSchema({ name: "description", label: "Description", optional: true }),
    ],
    relationships: [],
    ...overrides,
  });

const DESCRIPTION_METADATA_BUTTON = "field-metadata-description";

describe("NodeForm - metadata of each field", () => {
  const initialNodeSchemas = store.get(nodeSchemasAtom);
  const create = vi.fn();

  beforeAll(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
      deviceSchema(),
    ]);
  });

  afterAll(async () => {
    await cleanup();
    store.set(nodeSchemasAtom, initialNodeSchemas);
  });

  beforeEach(() => {
    create.mockReset().mockResolvedValue({ id: "device-1", __typename: "TestDevice" });
    vi.mocked(useCreateObjectMutation).mockReturnValue({ mutateAsync: create } as never);
    vi.mocked(useGetNumberPools).mockReturnValue({ data: [], isPending: false } as never);
    vi.mocked(getRelationships).mockResolvedValue([NETOPS]);
  });

  it("creates the object with the owners set on a field, even after the value changes", async () => {
    // GIVEN
    const component = await render(<NodeForm schema={deviceSchema()} />);
    await component.getByTestId(DESCRIPTION_METADATA_BUTTON).click();
    await component.getByRole("button", { name: "Owners", exact: true }).click();
    await component.getByRole("option", { name: "NetOps" }).click();
    await userEvent.keyboard("{Escape}");

    // WHEN
    await component.getByRole("textbox", { name: "Description" }).fill("Edge router");
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => create.mock.calls[0]?.[0].data.description)
      .toStrictEqual({ value: "Edge router", owners: [{ id: "group-netops" }] });
  });

  it("closes the owners and sources of a field even while an owner is set", async () => {
    // GIVEN
    const component = await render(<NodeForm schema={deviceSchema()} />);
    await component.getByTestId(DESCRIPTION_METADATA_BUTTON).click();
    await component.getByRole("button", { name: "Owners", exact: true }).click();
    await component.getByRole("option", { name: "NetOps" }).click();
    await userEvent.keyboard("{Escape}");

    // WHEN
    await component.getByTestId(DESCRIPTION_METADATA_BUTTON).click();

    // THEN
    await expect
      .element(component.getByTestId(DESCRIPTION_METADATA_BUTTON))
      .toHaveAttribute("aria-expanded", "false");
    await expect
      .element(component.getByTestId(DESCRIPTION_METADATA_BUTTON))
      .toHaveAccessibleDescription("Description: 1 owner, changed");
  });

  it("shows the owners an edited field holds itself without opening it", async () => {
    // GIVEN
    const currentObject = {
      description: generateNodeAttributeWithMetadata({
        value: "Edge router",
        ownership: {
          status: "has-owners",
          origin: { from: "self" },
          owners: { nodes: [NETOPS], deletedIds: [] },
        },
        sources: { nodes: [], deletedIds: [] },
      }),
    };

    // WHEN
    const component = await render(
      <NodeForm schema={deviceSchema()} currentObject={currentObject} isUpdate onSubmit={vi.fn()} />
    );

    // THEN
    await expect
      .element(component.getByTestId(DESCRIPTION_METADATA_BUTTON))
      .toHaveAttribute("aria-expanded", "false");
    await expect
      .element(component.getByTestId(DESCRIPTION_METADATA_BUTTON))
      .toHaveAccessibleDescription("Description: 1 owner");
  });

  it("leaves the owners and sources of each field unchanged in a bulk edit form until they are set", async () => {
    // WHEN
    const component = await render(<NodeForm schema={deviceSchema()} isBulkUpdate />);

    // THEN
    await expect
      .element(component.getByTestId(DESCRIPTION_METADATA_BUTTON))
      .toHaveAccessibleDescription("Description: owners left unchanged");
  });

  it("gives the bulk edit form the owners set on a field apart from its values", async () => {
    // GIVEN
    const onSubmit = vi.fn();
    const component = await render(
      <NodeForm schema={deviceSchema()} isBulkUpdate onSubmit={onSubmit} />
    );
    await component.getByTestId(DESCRIPTION_METADATA_BUTTON).click();
    await component.getByRole("button", { name: "Owners", exact: true }).click();
    await component.getByRole("option", { name: "NetOps" }).click();
    await userEvent.keyboard("{Escape}");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => onSubmit.mock.calls[0]?.[0])
      .toMatchObject({
        submittedValues: { description: { value: null } },
        bulkLineageMetadata: {
          fields: {
            description: {
              own: {
                owners: {
                  operation: "set",
                  value: { status: "has-owners", owners: { nodes: [NETOPS], deletedIds: [] } },
                },
                sources: { operation: "leave-unchanged" },
              },
            },
          },
        },
      });
    expect(onSubmit.mock.calls[0]?.[0].submittedValues.description).not.toHaveProperty("metadata");
  });
});
