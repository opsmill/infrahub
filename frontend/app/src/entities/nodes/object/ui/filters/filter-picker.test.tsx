import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { store } from "@/shared/stores";

import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import { FilterPicker } from "@/entities/nodes/object/ui/filters/filter-picker";
import { getFilterDefinitions } from "@/entities/nodes/object/ui/filters/get-filter-definitions";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import {
  clearUrlSearch,
  getAppliedFilters,
  seedFilters,
} from "../../../../../../tests/components/utils";
import { generateRelationshipNode } from "../../../../../../tests/fake/node";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");
vi.mock("@/entities/nodes/object/domain/use-cases/get-objects-count");

const NETOPS = generateRelationshipNode({
  id: "group-netops",
  display_label: "NetOps",
  __typename: "CoreAccountGroup",
});
const NETBOX = generateRelationshipNode({
  id: "repo-netbox",
  display_label: "netbox-sync",
  __typename: "CoreRepository",
});

const deviceSchema = generateNodeSchema({
  kind: "TestDevice",
  namespace: "Test",
  name: "Device",
  attributes: [generateAttributeSchema({ name: "name", label: "Name", kind: "Text" })],
  relationships: [
    generateRelationshipSchema({
      name: "site",
      label: "Site",
      peer: "TestSite",
      kind: "Attribute",
      cardinality: "one",
    }),
  ],
});

function DeviceFilterPicker() {
  const [filters] = useFilters();

  return <FilterPicker filterDefinitions={getFilterDefinitions(deviceSchema)} filters={filters} />;
}

describe("FilterPicker on a list of nodes", () => {
  beforeEach(() => {
    clearUrlSearch();
    store.set(nodeSchemasAtom, [
      deviceSchema,
      generateNodeSchema({ kind: "TestSite", namespace: "Test", name: "Site" }),
      generateNodeSchema({ kind: "CoreAccountGroup", namespace: "Core", name: "AccountGroup" }),
      generateNodeSchema({ kind: "CoreRepository", namespace: "Core", name: "Repository" }),
    ]);
    store.set(genericSchemasAtom, []);
    vi.mocked(getObjectsCount).mockResolvedValue(1);
    vi.mocked(getRelationships).mockImplementation(async ({ peer }) =>
      peer === "LineageSource" ? [NETBOX] : [NETOPS]
    );
  });

  afterEach(() => {
    store.set(nodeSchemasAtom, []);
    vi.resetAllMocks();
  });

  it("lists Owners and Sources after Updated by", async () => {
    // GIVEN
    const component = await render(<DeviceFilterPicker />);

    // WHEN
    await component.getByRole("button", { name: "Filter" }).click();

    // THEN
    const fields = component.getByRole("listbox", { name: "Filter fields" }).getByRole("option");
    await expect.element(fields.last()).toBeVisible();
    expect(fields.elements().map((option) => option.textContent)).toEqual([
      "Name",
      "Site",
      "Created at",
      "Updated at",
      "Created by",
      "Updated by",
      "Owners",
      "Sources",
    ]);
  });

  it("finds the Owners entry with the search of the menu", async () => {
    // GIVEN
    const component = await render(<DeviceFilterPicker />);
    await component.getByRole("button", { name: "Filter" }).click();

    // WHEN
    await component.getByRole("searchbox", { name: "Search" }).fill("own");

    // THEN
    const fields = component.getByRole("listbox", { name: "Filter fields" }).getByRole("option");
    await expect.element(fields).toHaveTextContent("Owners");
    expect(fields.elements()).toHaveLength(1);
  });

  it.each([
    { entry: "Owners", option: "NetOps", name: "node_metadata__owners__ids", value: NETOPS },
    { entry: "Sources", option: "netbox-sync", name: "node_metadata__sources__ids", value: NETBOX },
  ])(
    "filters the list on the picked node of the $entry entry and closes the menu",
    async ({ entry, option, name, value }) => {
      // GIVEN
      const component = await render(<DeviceFilterPicker />);
      await component.getByRole("button", { name: "Filter" }).click();
      await component.getByRole("option", { name: entry, exact: true }).click();
      await component.getByRole("option", { name: option }).click();

      // WHEN
      await component.getByRole("button", { name: "Apply" }).click();

      // THEN
      await expect
        .poll(() => getAppliedFilters())
        .toEqual([{ name, value: [{ id: value.id, display_label: value.display_label }] }]);
      await expect
        .element(component.getByRole("listbox", { name: "Filter fields" }))
        .not.toBeInTheDocument();
      await expect.element(component.getByRole("button", { name: "Filter 1" })).toBeVisible();
    }
  );

  it("offers 'owner is' and 'source is' for an attribute of the kind", async () => {
    // GIVEN
    const component = await render(<DeviceFilterPicker />);
    await component.getByRole("button", { name: "Filter" }).click();
    await component.getByRole("option", { name: "Name", exact: true }).click();

    // WHEN
    await component.getByRole("button", { name: "select a condition" }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "owner is" })).toBeVisible();
    await expect.element(component.getByRole("option", { name: "source is" })).toBeVisible();
  });

  it("offers no owner and source condition for a relationship", async () => {
    // GIVEN
    const component = await render(<DeviceFilterPicker />);
    await component.getByRole("button", { name: "Filter" }).click();
    await component.getByRole("option", { name: "Site", exact: true }).click();

    // WHEN
    await component.getByRole("button", { name: "select a condition" }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "is not empty" })).toBeVisible();
    await expect
      .element(component.getByRole("option", { name: "owner is" }))
      .not.toBeInTheDocument();
    await expect
      .element(component.getByRole("option", { name: "source is" }))
      .not.toBeInTheDocument();
  });

  it("counts each filter of an attribute, and the filters on the owners and sources of the nodes", async () => {
    // GIVEN
    seedFilters([
      { name: "name__value", value: "atl" },
      { name: "name__owner__id", value: { id: "group-netops", display_label: "NetOps" } },
      { name: "node_metadata__owners__ids", value: [{ id: "group-netops" }] },
      { name: "node_metadata__sources__ids", value: [{ id: "repo-netbox" }] },
    ]);

    // WHEN
    const component = await render(<DeviceFilterPicker />);

    // THEN
    await expect.element(component.getByRole("button", { name: "Filter 4" })).toBeVisible();
  });
});
