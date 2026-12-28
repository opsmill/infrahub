import { beforeEach, describe, expect, test, vi } from "vitest";

import {
  getObjectForEditing,
  type ObjectForEditing,
} from "@/entities/nodes/object/domain/use-cases/get-object-for-editing";
import { useGetObjectForEditing } from "@/entities/nodes/object/ui/queries/get-object-for-editing.query";
import type { NodeSchema } from "@/entities/schema/domain/model/schema";

import { render } from "../../../../../../tests/components/render";
import { generateNodeSchema } from "../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/domain/use-cases/get-object-for-editing");

function EditForm({ schema }: { schema: NodeSchema }) {
  const { data } = useGetObjectForEditing({
    schema,
    objectKind: "InfraDevice",
    objectId: "device-1",
  });

  return <p>{data ? `Editing ${data.objectDetails.display_label}` : "Loading"}</p>;
}

const objectForEditing = (displayLabel: string) =>
  ({
    objectDetails: { id: "device-1", display_label: displayLabel },
    profiles: [],
  }) as unknown as ObjectForEditing;

describe("useGetObjectForEditing", () => {
  beforeEach(() => {
    vi.mocked(getObjectForEditing).mockReset();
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
