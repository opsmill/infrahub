import { beforeEach, describe, expect, test, vi } from "vitest";

import { getRelationshipLineage } from "@/entities/nodes/object/domain/use-cases/get-relationship-lineage";

import { render } from "../../../../../../tests/components/render";
import { generateDataLineage } from "../../../../../../tests/fake/node";
import { generateRelationshipSchema } from "../../../../../../tests/fake/schema";
import { ObjectDetailsTab } from "./object-details-tab";

vi.mock("@/entities/nodes/object/domain/use-cases/get-relationship-lineage");
vi.mock("@/entities/nodes/relationships/ui/queries/get-relationship-count.query", () => ({
  useGetRelationshipCount: () => ({ isPending: false, data: 12 }),
}));

const NETOPS = {
  id: "group-netops",
  display_label: "NetOps",
  hfid: null,
  __typename: "CoreAccountGroup",
};
const REPOSITORY = {
  id: "repository-1",
  display_label: "ipam-config",
  hfid: null,
  __typename: "CoreRepository",
};

const renderTab = () => {
  const relationship = generateRelationshipSchema({
    name: "ip_addresses",
    identifier: "prefix__ip_addresses",
    label: "IP Addresses",
    kind: "Generic",
    cardinality: "many",
  });
  return render(
    <ObjectDetailsTab parentKind="IpamIPPrefix" parentId="prefix-1" relationship={relationship} />
  );
};

describe("ObjectDetailsTab", () => {
  beforeEach(() => {
    vi.mocked(getRelationshipLineage).mockResolvedValue(
      generateDataLineage({
        ownership: {
          status: "owners",
          origin: { from: "self" },
          owners: { nodes: [NETOPS], deletedCount: 0 },
        },
        sources: { nodes: [REPOSITORY], deletedCount: 0 },
      })
    );
  });

  test("keeps the count in the name of an IPAM relationship tab", async () => {
    // WHEN
    const component = await renderTab();

    // THEN
    await expect.element(component.getByRole("link", { name: "IP Addresses 12" })).toBeVisible();
  });

  test("opens the owners and the sources of a relationship from its IPAM tab", async () => {
    // GIVEN
    const component = await renderTab();
    await component.getByRole("link", { name: "IP Addresses 12" }).hover();

    // WHEN
    await component.getByRole("button", { name: "View IP Addresses metadata" }).click();

    // THEN
    const popover = component.getByTestId("metadata-tooltip");
    await expect.element(popover.getByRole("button", { name: "NetOps" })).toBeVisible();
    await expect.element(popover.getByRole("link", { name: REPOSITORY.id })).toBeVisible();
  });
});
