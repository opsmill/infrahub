import { beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { getRelationshipLineageMetadata } from "@/entities/nodes/object/domain/use-cases/get-relationship-lineage-metadata";

import { render } from "../../../../../../tests/components/render";
import { generateLineageMetadata } from "../../../../../../tests/fake/node";
import { generateRelationshipSchema } from "../../../../../../tests/fake/schema";
import { ObjectDetailsTab } from "./object-details-tab";

vi.mock("@/entities/nodes/object/domain/use-cases/get-relationship-lineage-metadata");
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

const LINEAGE = generateLineageMetadata({
  ownership: {
    status: "has-owners",
    origin: { from: "self" },
    owners: { nodes: [NETOPS], deletedIds: [] },
  },
  sources: { nodes: [REPOSITORY], deletedIds: [] },
});

const renderTab = () => {
  const relationship = generateRelationshipSchema({
    name: "ip_addresses",
    identifier: "prefix__ip_addresses",
    label: "IP Addresses",
    kind: "Generic",
    cardinality: "many",
  });
  // Tab rows are flex rows, which size each tab to its content.
  return render(
    <div className="flex">
      <ObjectDetailsTab parentKind="IpamIPPrefix" parentId="prefix-1" relationship={relationship} />
    </div>
  );
};

describe("ObjectDetailsTab", () => {
  beforeEach(() => {
    vi.mocked(getRelationshipLineageMetadata).mockResolvedValue(LINEAGE);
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

  test("opens the tab when a click lands above its info button", async () => {
    // GIVEN
    const component = await renderTab();
    const tab = component.getByRole("link", { name: "IP Addresses 12" });
    await tab.hover();
    const tabBox = tab.element().getBoundingClientRect();
    const buttonBox = component
      .getByRole("button", { name: "View IP Addresses metadata" })
      .element()
      .getBoundingClientRect();

    // WHEN
    await tab.click({ position: { x: buttonBox.left + buttonBox.width / 2 - tabBox.left, y: 2 } });

    // THEN
    await expect.element(tab).toHaveAttribute("aria-current", "page");
  });

  test("loads the owners again when the popover reopens after a failed request", async () => {
    // GIVEN
    let isBackendDown = true;
    vi.mocked(getRelationshipLineageMetadata).mockImplementation(async () => {
      if (isBackendDown) throw new Error("Network error");
      return LINEAGE;
    });
    const component = await renderTab();
    await component.getByRole("link", { name: "IP Addresses 12" }).hover();
    const infoButton = component.getByRole("button", { name: "View IP Addresses metadata" });
    await infoButton.click();
    await expect.element(component.getByText("Network error")).toBeVisible();
    await userEvent.keyboard("{Escape}");
    await expect.element(component.getByTestId("metadata-tooltip")).not.toBeInTheDocument();
    isBackendDown = false;

    // WHEN
    await infoButton.click();

    // THEN
    const popover = component.getByTestId("metadata-tooltip");
    await expect.element(popover.getByRole("button", { name: "NetOps" })).toBeVisible();
  });
});
