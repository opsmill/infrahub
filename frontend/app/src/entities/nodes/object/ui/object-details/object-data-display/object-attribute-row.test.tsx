import { describe, expect, it } from "vitest";
import { userEvent } from "vitest/browser";

import type {
  NodeAttributeWithMetadata,
  NodeObjectWithMetadata,
} from "@/entities/nodes/object/domain/model/node";

import { render } from "../../../../../../../tests/components/render";
import { visibleOpacity } from "../../../../../../../tests/components/utils";
import { generatePermission } from "../../../../../../../tests/fake/permission";
import { generateAttributeSchema } from "../../../../../../../tests/fake/schema";
import { ObjectAttributeRow } from "./object-attribute-row";

describe("ObjectAttributeRow", () => {
  const attributeSchema = generateAttributeSchema({ name: "name", label: "Name" });
  const permission = generatePermission();
  const attributeData: NodeAttributeWithMetadata = {
    value: "Device name",
    updated_at: "2024-01-01T00:00:00Z",
    is_protected: true,
    is_default: false,
    is_from_profile: false,
    is_visible: true,
    source: null,
    owner: null,
  };
  const objectData: NodeObjectWithMetadata = {
    id: "device-1",
    display_label: "Device name",
    __typename: "TestDevice",
    name: attributeData,
  };

  it("shows the metadata icon while the pointer is over the row", async () => {
    // GIVEN
    const component = await render(
      <ObjectAttributeRow
        attributeSchema={attributeSchema}
        attributeData={attributeData}
        permission={permission}
        objectData={objectData}
      />
    );
    const icon = component
      .getByRole("button", { name: "View metadata" })
      .element()
      .querySelector("iconify-icon");
    if (!icon) throw new Error("Missing metadata icon");
    await userEvent.hover(document.body, { position: { x: 1200, y: 700 } });
    await expect.poll(() => visibleOpacity(icon)).toBe(0);

    // WHEN
    await component.getByText("Name", { exact: true }).hover();

    // THEN
    await expect.poll(() => visibleOpacity(icon)).toBe(1);
  });

  it.each([true, false])(
    "shows the lock icon before the metadata icon only when protected (%s)",
    async (isProtected) => {
      // WHEN
      const component = await render(
        <ObjectAttributeRow
          attributeSchema={attributeSchema}
          attributeData={{ ...attributeData, is_protected: isProtected }}
          permission={permission}
          objectData={objectData}
        />
      );

      // THEN
      const lock = component.container.querySelector("svg.lucide-lock");
      if (isProtected) {
        const metadataButton = component.getByRole("button", { name: "View metadata" }).element();
        expect(lock?.nextElementSibling?.contains(metadataButton)).toBe(true);
      } else {
        expect(lock).toBeNull();
      }
    }
  );
});
