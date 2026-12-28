import { act } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { store } from "@/shared/stores";

import {
  getObjectForEditing,
  type ObjectForEditing,
} from "@/entities/nodes/object/domain/use-cases/get-object-for-editing";
import {
  getObjectForEditingQueryOptions,
  useGetObjectForEditing,
} from "@/entities/nodes/object/ui/queries/get-object-for-editing.query";
import type { NodeSchema, TemplateSchema } from "@/entities/schema/domain/model/schema";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import { generateNodeSchema, generateTemplateSchema } from "../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/domain/use-cases/get-object-for-editing");

function EditForm({ schema }: { schema: NodeSchema | TemplateSchema }) {
  const { data } = useGetObjectForEditing({
    schema,
    objectKind: "InfraDevice",
    objectId: "device-1",
  });

  return <p>{data ? `Editing ${data.objectDetails.display_label}` : "Loading"}</p>;
}

const objectForEditing = (displayLabel: string): ObjectForEditing => ({
  objectDetails: { id: "device-1", display_label: displayLabel, __typename: "InfraDevice" },
  objectLineageMetadata: null,
  targetLineageMetadata: null,
  profiles: [],
});

describe("getObjectForEditingQueryOptions", () => {
  test("keeps the values of an edit form for 2 seconds only, also while nothing changes in this browser", () => {
    // WHEN
    const options = getObjectForEditingQueryOptions({
      schema: generateNodeSchema(),
      objectKind: "InfraDevice",
      objectId: "device-1",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(options.staleTime).toBe(2000);
  });
});

describe("useGetObjectForEditing", () => {
  beforeEach(() => {
    vi.mocked(getObjectForEditing).mockReset();
  });

  afterEach(() => {
    store.set(nodeSchemasAtom, []);
  });

  test("does not show values fetched with an older version of the schema", async () => {
    // GIVEN
    const schema = generateNodeSchema({ kind: "InfraDevice", hash: "before" });
    vi.mocked(getObjectForEditing).mockResolvedValue(objectForEditing("atl1-edge1"));
    const component = await render(<EditForm key="before" schema={schema} />);
    await expect.element(component.getByText("Editing atl1-edge1")).toBeVisible();
    vi.mocked(getObjectForEditing).mockReturnValue(new Promise(() => {}));

    // WHEN
    await component.rerender(<EditForm key="after" schema={{ ...schema, hash: "after" }} />);

    // THEN
    await expect.element(component.getByText("Loading")).toBeVisible();
  });

  test("does not show template values fetched with an older version of the target schema", async () => {
    // GIVEN
    const target = generateNodeSchema({ kind: "InfraDevice", hash: "before" });
    const template = generateTemplateSchema({
      name: "InfraDevice",
      kind: "TemplateInfraDevice",
      hash: "template",
    });
    store.set(nodeSchemasAtom, [target]);
    vi.mocked(getObjectForEditing).mockResolvedValue(objectForEditing("edge-template"));
    const component = await render(<EditForm schema={template} />);
    await expect.element(component.getByText("Editing edge-template")).toBeVisible();
    vi.mocked(getObjectForEditing).mockReturnValue(new Promise(() => {}));

    // WHEN
    await act(async () => store.set(nodeSchemasAtom, [{ ...target, hash: "after" }]));

    // THEN
    await expect.element(component.getByText("Loading")).toBeVisible();
  });

  test("shows the fetched values at once when the form opens again with the same schema", async () => {
    // GIVEN
    const schema = generateNodeSchema({ kind: "InfraDevice", hash: "same" });
    vi.mocked(getObjectForEditing).mockResolvedValue(objectForEditing("atl1-edge1"));
    const component = await render(<EditForm key="first" schema={schema} />);
    await expect.element(component.getByText("Editing atl1-edge1")).toBeVisible();
    vi.mocked(getObjectForEditing).mockReturnValue(new Promise(() => {}));

    // WHEN
    await component.rerender(<EditForm key="second" schema={{ ...schema }} />);

    // THEN
    await expect.element(component.getByText("Editing atl1-edge1")).toBeVisible();
  });
});
