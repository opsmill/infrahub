import { expect, it, vi } from "vitest";

import { render } from "../../../../../../tests/components/render";
import { generateRelationshipNode } from "../../../../../../tests/fake/node";
import { LineageMetadataSelect } from "./lineage-metadata-select";

it("keeps a long read-only owner label inside a narrow metadata row", async () => {
  const owner = generateRelationshipNode({
    __typename: "CoreAccountGroup",
    display_label: "network-team-".repeat(12),
  });
  const component = await render(
    <div data-testid="row" className="w-52">
      <LineageMetadataSelect
        variant="row"
        disabledReason="Cannot transfer ownership"
        label="Owners"
        peer="LineageOwner"
        itemName="owner"
        value={{ nodes: [owner], deletedIds: [] }}
        onChange={vi.fn()}
        placeholder="No owner"
      />
    </div>
  );

  const row = component.getByTestId("row").element();
  await expect.element(component.getByText("Cannot transfer ownership")).toBeVisible();
  expect(row.scrollWidth).toBeLessThanOrEqual(row.clientWidth);
});
