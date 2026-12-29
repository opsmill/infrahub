import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { store } from "@/shared/stores";

import { ActiveFilterTags } from "@/entities/nodes/filters/ui/active-filter-tags";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import type { FilterDefinition } from "@/entities/nodes/object/domain/model/filter-definition";
import {
  METADATA_OWNERS,
  METADATA_SOURCES,
} from "@/entities/nodes/object/domain/model/metadata-filter-definitions";
import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import { mapFieldToDefinition } from "@/entities/nodes/object/ui/filters/get-filter-definitions";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../tests/components/render";
import {
  clearUrlSearch,
  getAppliedFilters,
  seedFilters,
} from "../../../../../tests/components/utils";
import { generateRelationshipNode } from "../../../../../tests/fake/node";
import { generateAttributeSchema, generateNodeSchema } from "../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");
vi.mock("@/entities/nodes/object/domain/use-cases/get-objects-count");

const NETOPS = generateRelationshipNode({
  id: "group-netops",
  display_label: "NetOps",
  __typename: "CoreAccountGroup",
});
const SECURITY = generateRelationshipNode({
  id: "group-security",
  display_label: "Security",
  __typename: "CoreAccountGroup",
});
const NETBOX = generateRelationshipNode({
  id: "repo-netbox",
  display_label: "netbox-sync",
  __typename: "CoreRepository",
});

const VALUE_FILTER = { name: "name__value", value: "atl" };
const OWNER_FILTER = {
  name: "name__owner__id",
  value: { id: "group-security", display_label: "Security" },
};
const SOURCE_FILTER = {
  name: "name__source__id",
  value: { id: "repo-netbox", display_label: "netbox-sync" },
};
const NODE_OWNERS_FILTER = {
  name: "node_metadata__owners__ids",
  value: [{ id: "group-netops", display_label: "NetOps" }],
};
const NODE_SOURCES_FILTER = {
  name: "node_metadata__sources__ids",
  value: [{ id: "repo-netbox", display_label: "netbox-sync" }],
};

const FILTER_DEFINITIONS: Record<string, FilterDefinition> = {
  name: mapFieldToDefinition(
    "TestDevice",
    generateAttributeSchema({ name: "name", label: "Name", kind: "Text" })
  ),
  [METADATA_OWNERS.name]: METADATA_OWNERS,
  [METADATA_SOURCES.name]: METADATA_SOURCES,
};

function DeviceFilterTags() {
  const [filters, setFilters] = useFilters();

  return (
    <ActiveFilterTags
      filters={filters}
      setFilters={setFilters}
      filterDefinitions={FILTER_DEFINITIONS}
    />
  );
}

type Component = Awaited<ReturnType<typeof render>>;

const tag = (component: Component, name: string) =>
  component.getByRole("row", { name, exact: true });

describe("ActiveFilterTags with owner and source filters", () => {
  beforeEach(() => {
    clearUrlSearch();
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccountGroup", namespace: "Core", name: "AccountGroup" }),
      generateNodeSchema({ kind: "CoreRepository", namespace: "Core", name: "Repository" }),
    ]);
    store.set(genericSchemasAtom, []);
    vi.mocked(getObjectsCount).mockResolvedValue(3);
    vi.mocked(getRelationships).mockResolvedValue([NETOPS, SECURITY, NETBOX]);
  });

  afterEach(() => {
    store.set(nodeSchemasAtom, []);
    vi.resetAllMocks();
  });

  it("shows one tag for each filter of an attribute and of the nodes", async () => {
    // GIVEN
    seedFilters([
      VALUE_FILTER,
      OWNER_FILTER,
      SOURCE_FILTER,
      NODE_OWNERS_FILTER,
      NODE_SOURCES_FILTER,
    ]);

    // WHEN
    const component = await render(<DeviceFilterTags />);

    // THEN
    await expect.element(tag(component, "Name contains atl")).toBeVisible();
    await expect.element(tag(component, "Name owner is Security")).toBeVisible();
    await expect.element(tag(component, "Name source is netbox-sync")).toBeVisible();
    await expect.element(tag(component, "Owners is NetOps")).toBeVisible();
    await expect.element(tag(component, "Sources is netbox-sync")).toBeVisible();
  });

  it.each([
    { tagName: "Name contains atl", condition: "contains" },
    { tagName: "Name owner is Security", condition: "owner is" },
    { tagName: "Name source is netbox-sync", condition: "source is" },
  ])(
    "opens the form of the attribute on '$condition' from the tag '$tagName'",
    async ({ tagName, condition }) => {
      // GIVEN
      seedFilters([VALUE_FILTER, OWNER_FILTER, SOURCE_FILTER]);
      const component = await render(<DeviceFilterTags />);

      // WHEN
      await tag(component, tagName).click();

      // THEN
      await expect
        .element(component.getByRole("button", { name: "select a condition" }))
        .toHaveTextContent(condition);
    }
  );

  it("opens the form of the source tag with the source of the attribute selected", async () => {
    // GIVEN
    seedFilters([VALUE_FILTER, OWNER_FILTER, SOURCE_FILTER]);
    const component = await render(<DeviceFilterTags />);

    // WHEN
    await tag(component, "Name source is netbox-sync").click();

    // THEN
    await expect
      .element(component.getByRole("option", { name: "netbox-sync" }))
      .toHaveAttribute("aria-selected", "true");
    await expect
      .element(component.getByRole("option", { name: "Security" }))
      .toHaveAttribute("aria-selected", "false");
  });

  it("opens the Owners form from its tag, with the owner selected", async () => {
    // GIVEN
    seedFilters([NODE_OWNERS_FILTER, NODE_SOURCES_FILTER]);
    const component = await render(<DeviceFilterTags />);

    // WHEN
    await tag(component, "Owners is NetOps").click();

    // THEN
    await expect.element(component.getByRole("listbox", { name: "Owners" })).toBeVisible();
    await expect
      .element(component.getByRole("option", { name: "NetOps" }))
      .toHaveAttribute("aria-selected", "true");
  });

  it("changes the owner from the tag and keeps the other filters of the attribute", async () => {
    // GIVEN
    seedFilters([VALUE_FILTER, OWNER_FILTER, SOURCE_FILTER]);
    const component = await render(<DeviceFilterTags />);
    await tag(component, "Name owner is Security").click();
    await component.getByRole("option", { name: "NetOps" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([
        VALUE_FILTER,
        { name: "name__owner__id", value: { id: "group-netops", display_label: "NetOps" } },
        SOURCE_FILTER,
      ]);
    await expect.element(tag(component, "Name owner is NetOps")).toBeVisible();
    await expect
      .element(component.getByRole("listbox", { name: "Owners" }))
      .not.toBeInTheDocument();
  });

  it.each([
    { tagName: "Name owner is Security", remaining: [VALUE_FILTER, SOURCE_FILTER] },
    { tagName: "Name source is netbox-sync", remaining: [VALUE_FILTER, OWNER_FILTER] },
    { tagName: "Name contains atl", remaining: [OWNER_FILTER, SOURCE_FILTER] },
  ])("removes only the filter of the tag '$tagName'", async ({ tagName, remaining }) => {
    // GIVEN
    seedFilters([VALUE_FILTER, OWNER_FILTER, SOURCE_FILTER]);
    const component = await render(<DeviceFilterTags />);

    // WHEN
    await tag(component, tagName).getByRole("button", { name: "Remove" }).click();

    // THEN
    await expect.poll(() => getAppliedFilters()).toEqual(remaining);
  });

  it("removes the Owners filter from its tag and keeps the Sources filter", async () => {
    // GIVEN
    seedFilters([NODE_OWNERS_FILTER, NODE_SOURCES_FILTER]);
    const component = await render(<DeviceFilterTags />);

    // WHEN
    await tag(component, "Owners is NetOps").getByRole("button", { name: "Remove" }).click();

    // THEN
    await expect.poll(() => getAppliedFilters()).toEqual([NODE_SOURCES_FILTER]);
  });

  it("shows no tag for an owner filter whose value is not a node", async () => {
    // GIVEN
    seedFilters([VALUE_FILTER, { name: "name__owner__id", value: "group-security" }]);

    // WHEN
    const component = await render(<DeviceFilterTags />);

    // THEN
    await expect.element(tag(component, "Name contains atl")).toBeVisible();
    expect(component.getByRole("row").elements()).toHaveLength(1);
  });
});
