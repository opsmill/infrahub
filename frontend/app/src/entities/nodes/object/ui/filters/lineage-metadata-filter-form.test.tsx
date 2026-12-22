import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { store } from "@/shared/stores";

import {
  METADATA_OWNERS,
  METADATA_SOURCES,
} from "@/entities/nodes/object/domain/model/metadata-filter-definitions";
import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import { LineageMetadataFilterForm } from "@/entities/nodes/object/ui/filters/lineage-metadata-filter-form";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import {
  clearUrlSearch,
  getAppliedFilters,
  seedFilters,
  waitForUrlWrite,
} from "../../../../../../tests/components/utils";
import { generateRelationshipNode } from "../../../../../../tests/fake/node";
import { generateNodeSchema } from "../../../../../../tests/fake/schema";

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

const NETOPS_VALUE = { id: "group-netops", display_label: "NetOps" };
const SECURITY_VALUE = { id: "group-security", display_label: "Security" };
const NAME_FILTER = { name: "name__value", value: "atl" };

describe("LineageMetadataFilterForm", () => {
  beforeEach(() => {
    clearUrlSearch();
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccountGroup", namespace: "Core", name: "AccountGroup" }),
      generateNodeSchema({ kind: "CoreRepository", namespace: "Core", name: "Repository" }),
    ]);
    store.set(genericSchemasAtom, []);
    vi.mocked(getObjectsCount).mockResolvedValue(2);
    vi.mocked(getRelationships).mockImplementation(async ({ peer }) =>
      peer === "LineageSource" ? [NETBOX] : [NETOPS, SECURITY]
    );
  });

  afterEach(() => {
    store.set(nodeSchemasAtom, []);
    vi.resetAllMocks();
  });

  it("lists the owners to pick from, after the label and the one condition 'is'", async () => {
    // GIVEN
    const definition = METADATA_OWNERS;
    vi.mocked(getRelationships).mockResolvedValue([NETOPS, SECURITY, NETBOX]);

    // WHEN
    const component = await render(<LineageMetadataFilterForm definition={definition} />);

    // THEN
    await expect.element(component.getByText("Owners", { exact: true })).toBeVisible();
    await expect.element(component.getByText("is", { exact: true })).toBeVisible();
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    await expect.element(component.getByRole("option", { name: "Security" })).toBeVisible();
    await expect
      .element(component.getByRole("option", { name: "netbox-sync" }))
      .not.toBeInTheDocument();
    await expect
      .element(component.getByRole("button", { name: "select a condition" }))
      .not.toBeInTheDocument();
    expect(vi.mocked(getRelationships).mock.calls.map(([params]) => params.peer)).toEqual([
      "LineageOwner",
    ]);
  });

  it("lists the sources to pick from for the Sources filter", async () => {
    // GIVEN
    const definition = METADATA_SOURCES;

    // WHEN
    const component = await render(<LineageMetadataFilterForm definition={definition} />);

    // THEN
    await expect.element(component.getByText("Sources", { exact: true })).toBeVisible();
    await expect.element(component.getByRole("option", { name: "netbox-sync" })).toBeVisible();
    expect(vi.mocked(getRelationships).mock.calls.map(([params]) => params.peer)).toEqual([
      "LineageSource",
    ]);
  });

  it("does not filter before Apply is clicked", async () => {
    // GIVEN
    const component = await render(<LineageMetadataFilterForm definition={METADATA_OWNERS} />);

    // WHEN
    await component.getByRole("option", { name: "NetOps" }).click();

    // THEN
    await expect
      .element(component.getByRole("option", { name: "NetOps" }))
      .toHaveAttribute("aria-selected", "true");
    await waitForUrlWrite();
    expect(getAppliedFilters()).toEqual([]);
  });

  it("filters on the picked owner on Apply, and keeps the other filters", async () => {
    // GIVEN
    seedFilters([NAME_FILTER]);
    const onSuccess = vi.fn();
    const component = await render(
      <LineageMetadataFilterForm definition={METADATA_OWNERS} onSuccess={onSuccess} />
    );
    await component.getByRole("option", { name: "NetOps" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([NAME_FILTER, { name: "node_metadata__owners__ids", value: [NETOPS_VALUE] }]);
    expect(onSuccess).toHaveBeenCalledOnce();
  });

  it("filters on the picked source under the sources filter name", async () => {
    // GIVEN
    const component = await render(<LineageMetadataFilterForm definition={METADATA_SOURCES} />);
    await component.getByRole("option", { name: "netbox-sync" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([
        {
          name: "node_metadata__sources__ids",
          value: [{ id: "repo-netbox", display_label: "netbox-sync" }],
        },
      ]);
  });

  it("keeps one owner: the last one picked", async () => {
    // GIVEN
    const component = await render(<LineageMetadataFilterForm definition={METADATA_OWNERS} />);
    await component.getByRole("option", { name: "NetOps" }).click();
    await component.getByRole("option", { name: "Security" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([{ name: "node_metadata__owners__ids", value: [SECURITY_VALUE] }]);
  });

  it("opens with the owner of the current filter selected", async () => {
    // GIVEN
    seedFilters([{ name: "node_metadata__owners__ids", value: [SECURITY_VALUE] }]);

    // WHEN
    const component = await render(<LineageMetadataFilterForm definition={METADATA_OWNERS} />);

    // THEN
    await expect
      .element(component.getByRole("option", { name: "Security" }))
      .toHaveAttribute("aria-selected", "true");
    await expect
      .element(component.getByRole("option", { name: "NetOps" }))
      .toHaveAttribute("aria-selected", "false");
  });

  it("shows and clears the current owner even when it is outside the loaded options", async () => {
    const ownerFilter = { name: "node_metadata__owners__ids", value: [SECURITY_VALUE] };
    seedFilters([ownerFilter, NAME_FILTER]);
    vi.mocked(getRelationships).mockResolvedValue([NETOPS]);
    const component = await render(<LineageMetadataFilterForm definition={METADATA_OWNERS} />);

    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    await expect.element(component.getByText("Security", { exact: true })).toBeVisible();
    await component.getByRole("button", { name: "Clear owner" }).click();
    await expect.element(component.getByText("Security", { exact: true })).not.toBeInTheDocument();
    expect(getAppliedFilters()).toEqual([ownerFilter, NAME_FILTER]);
    await component.getByRole("button", { name: "Apply" }).click();
    await expect.poll(() => getAppliedFilters()).toEqual([NAME_FILTER]);
  });

  it("keeps the selected owner when it is clicked again", async () => {
    // GIVEN
    seedFilters([{ name: "node_metadata__owners__ids", value: [SECURITY_VALUE] }]);
    const component = await render(<LineageMetadataFilterForm definition={METADATA_OWNERS} />);
    await component.getByRole("option", { name: "Security" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    await waitForUrlWrite();

    // THEN
    expect(getAppliedFilters()).toEqual([
      { name: "node_metadata__owners__ids", value: [SECURITY_VALUE] },
    ]);
  });

  it("replaces the current owner where its filter was", async () => {
    // GIVEN
    seedFilters([
      { name: "node_metadata__owners__ids", value: [SECURITY_VALUE] },
      NAME_FILTER,
      { name: "node_metadata__sources__ids", value: [SECURITY_VALUE] },
    ]);
    const component = await render(<LineageMetadataFilterForm definition={METADATA_OWNERS} />);
    await component.getByRole("option", { name: "NetOps" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([
        { name: "node_metadata__owners__ids", value: [NETOPS_VALUE] },
        NAME_FILTER,
        { name: "node_metadata__sources__ids", value: [SECURITY_VALUE] },
      ]);
  });

  it("adds no filter on Apply when no owner is picked", async () => {
    // GIVEN
    seedFilters([NAME_FILTER]);
    const component = await render(<LineageMetadataFilterForm definition={METADATA_OWNERS} />);
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    await waitForUrlWrite();

    // THEN
    expect(getAppliedFilters()).toEqual([NAME_FILTER]);
  });

  it("replaces a filter on nodes without owners, which contradicts a picked owner", async () => {
    // GIVEN
    seedFilters([{ name: "node_metadata__owners__isnull", value: true }]);
    const component = await render(<LineageMetadataFilterForm definition={METADATA_OWNERS} />);
    await component.getByRole("option", { name: "NetOps" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([{ name: "node_metadata__owners__ids", value: [NETOPS_VALUE] }]);
  });

  it("keeps a filter on nodes without owners when no owner is picked", async () => {
    // GIVEN
    seedFilters([{ name: "node_metadata__owners__isnull", value: true }]);
    const component = await render(<LineageMetadataFilterForm definition={METADATA_OWNERS} />);
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    await waitForUrlWrite();

    // THEN
    expect(getAppliedFilters()).toEqual([{ name: "node_metadata__owners__isnull", value: true }]);
  });

  it("selects no owner when the value of the current filter is not a list of nodes", async () => {
    // GIVEN
    seedFilters([{ name: "node_metadata__owners__ids", value: "group-security" }]);

    // WHEN
    const component = await render(<LineageMetadataFilterForm definition={METADATA_OWNERS} />);

    // THEN
    await expect
      .element(component.getByRole("option", { name: "Security" }))
      .toHaveAttribute("aria-selected", "false");
  });

  it("keeps the filter of another field whose name starts with its name", async () => {
    // GIVEN
    const otherFilter = { name: "node_metadata__owners_team__value", value: "network" };
    seedFilters([otherFilter]);
    const component = await render(<LineageMetadataFilterForm definition={METADATA_OWNERS} />);
    await component.getByRole("option", { name: "NetOps" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([otherFilter, { name: "node_metadata__owners__ids", value: [NETOPS_VALUE] }]);
  });
});
