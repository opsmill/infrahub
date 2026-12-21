import { describe, expect, test, vi } from "vitest";

import { CoreFileForm } from "@/shared/components/form/core-file-form";

import { render } from "../../../../tests/components/render";
import {
  generateAttributeSchema,
  generateDetailsSectionSchema,
  generateNodeSchema,
  generateSectionSchema,
} from "../../../../tests/fake/schema";

vi.mock("@/entities/resource-manager/ui/queries/get-number-pools.query", () => ({
  useGetNumberPools: () => ({ data: [], isPending: false }),
}));

describe("CoreFileForm", () => {
  test("renders one panel per section of the kind", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      kind: "TestContract",
      inherit_from: ["CoreFileObject"],
      sections: [
        generateDetailsSectionSchema(),
        generateSectionSchema({ name: "legal", label: "Legal" }),
      ],
      attributes: [
        generateAttributeSchema({ name: "name", label: "Name" }),
        generateAttributeSchema({ name: "signatory", label: "Signatory", section: "legal" }),
      ],
      relationships: [],
    });

    // WHEN
    const component = await render(<CoreFileForm schema={schema} />);

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Legal" }).getByLabelText("Signatory"))
      .toBeVisible();
    await expect
      .element(component.getByRole("region", { name: "Details" }).getByLabelText("Name"))
      .toBeVisible();
  });
});
