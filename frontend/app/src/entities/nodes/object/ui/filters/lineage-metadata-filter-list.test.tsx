import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { store } from "@/shared/stores";

import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import { LineageMetadataFilterList } from "@/entities/nodes/object/ui/filters/lineage-metadata-filter-list";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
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

const RENDER_AFTER_FAILURE_MS = 300;

describe("LineageMetadataFilterList", () => {
  beforeEach(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccountGroup", namespace: "Core", name: "AccountGroup" }),
    ]);
    store.set(genericSchemasAtom, []);
    vi.mocked(getObjectsCount).mockResolvedValue(2);
    vi.mocked(getRelationships).mockResolvedValue([NETOPS, SECURITY]);
  });

  afterEach(() => {
    store.set(nodeSchemasAtom, []);
    vi.resetAllMocks();
  });

  it("gives the id and the label of the picked owner", async () => {
    // GIVEN
    const onSelect = vi.fn();
    const component = await render(
      <LineageMetadataFilterList lineageMetadataKey="owner" selectedId={null} onSelect={onSelect} />
    );

    // WHEN
    await component.getByRole("option", { name: "Security" }).click();

    // THEN
    expect(onSelect).toHaveBeenCalledExactlyOnceWith({
      id: "group-security",
      display_label: "Security",
    });
  });

  it("gives the id as the label of an owner whose kind the schema does not have", async () => {
    // GIVEN
    vi.mocked(getRelationships).mockResolvedValue([
      generateRelationshipNode({ id: "group-unknown", display_label: "", __typename: "Unknown" }),
    ]);
    const onSelect = vi.fn();
    const component = await render(
      <LineageMetadataFilterList lineageMetadataKey="owner" selectedId={null} onSelect={onSelect} />
    );

    // WHEN
    await component.getByRole("option", { name: "group-unknown" }).click();

    // THEN
    expect(onSelect).toHaveBeenCalledExactlyOnceWith({
      id: "group-unknown",
      display_label: "group-unknown",
    });
  });

  it("names the list after what it lists", async () => {
    // GIVEN
    const lineageMetadataKey = "source";

    // WHEN
    const component = await render(
      <LineageMetadataFilterList
        lineageMetadataKey={lineageMetadataKey}
        selectedId={null}
        onSelect={vi.fn()}
      />
    );

    // THEN
    await expect.element(component.getByRole("listbox", { name: "Sources" })).toBeVisible();
  });

  it("searches the owners on the server with the typed text", async () => {
    // GIVEN
    const component = await render(
      <LineageMetadataFilterList lineageMetadataKey="owner" selectedId={null} onSelect={vi.fn()} />
    );
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    vi.mocked(getRelationships).mockResolvedValue([SECURITY]);

    // WHEN
    await component.getByRole("searchbox", { name: "Search" }).fill("sec");

    // THEN
    await expect.element(component.getByRole("option", { name: "NetOps" })).not.toBeInTheDocument();
    await expect.element(component.getByRole("option", { name: "Security" })).toBeVisible();
    expect(vi.mocked(getRelationships)).toHaveBeenLastCalledWith(
      expect.objectContaining({ peer: "LineageOwner", search: "sec" })
    );
  });

  it("keeps the selection when a search hides the selected owner", async () => {
    // GIVEN
    const onSelect = vi.fn();
    const component = await render(
      <LineageMetadataFilterList
        lineageMetadataKey="owner"
        selectedId="group-netops"
        onSelect={onSelect}
      />
    );
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    vi.mocked(getRelationships).mockResolvedValue([SECURITY]);

    // WHEN
    await component.getByRole("searchbox", { name: "Search" }).fill("sec");

    // THEN
    await expect
      .element(component.getByRole("option", { name: "Security" }))
      .toHaveAttribute("aria-selected", "false");
    expect(onSelect).not.toHaveBeenCalled();
  });

  it.each([
    { lineageMetadataKey: "owner" as const, message: "No owners found" },
    { lineageMetadataKey: "source" as const, message: "No sources found" },
  ])("says '$message' when the search matches nothing", async ({ lineageMetadataKey, message }) => {
    // GIVEN
    const component = await render(
      <LineageMetadataFilterList
        lineageMetadataKey={lineageMetadataKey}
        selectedId={null}
        onSelect={vi.fn()}
      />
    );
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    vi.mocked(getRelationships).mockResolvedValue([]);

    // WHEN
    await component.getByRole("searchbox", { name: "Search" }).fill("zzz");

    // THEN
    await expect.element(component.getByText(message)).toBeVisible();
    await expect.element(component.getByRole("option", { name: "NetOps" })).not.toBeInTheDocument();
    expect(vi.mocked(getRelationships)).toHaveBeenLastCalledWith(
      expect.objectContaining({ search: "zzz" })
    );
  });

  it("says 'No owners found' when there is no owner to pick", async () => {
    // GIVEN
    vi.mocked(getObjectsCount).mockResolvedValue(0);
    vi.mocked(getRelationships).mockResolvedValue([]);

    // WHEN
    const component = await render(
      <LineageMetadataFilterList lineageMetadataKey="owner" selectedId={null} onSelect={vi.fn()} />
    );

    // THEN
    await expect.element(component.getByText("No owners found")).toBeVisible();
  });

  it("does not say 'No owners found' while the owners load", async () => {
    // GIVEN
    vi.mocked(getRelationships).mockReturnValue(new Promise(() => {}));

    // WHEN
    const component = await render(
      <LineageMetadataFilterList lineageMetadataKey="owner" selectedId={null} onSelect={vi.fn()} />
    );

    // THEN
    await expect.element(component.getByText("loading...")).toBeVisible();
    await expect.element(component.getByText("No owners found")).not.toBeInTheDocument();
  });

  it("shows the error when the owners cannot be loaded", async () => {
    // GIVEN
    vi.mocked(getRelationships).mockRejectedValue(new Error("Permission denied"));

    // WHEN
    const component = await render(
      <LineageMetadataFilterList lineageMetadataKey="owner" selectedId={null} onSelect={vi.fn()} />
    );

    // THEN
    await expect.element(component.getByText("Permission denied")).toBeVisible();
  });

  it("keeps the loaded owners when the next page cannot be loaded", async () => {
    // GIVEN
    const PAGE_SIZE = 40;
    const firstPage = Array.from({ length: PAGE_SIZE }, (_, index) =>
      generateRelationshipNode({
        id: `group-${index}`,
        display_label: `Group ${index}`,
        __typename: "CoreAccountGroup",
      })
    );
    vi.mocked(getObjectsCount).mockResolvedValue(PAGE_SIZE + 1);
    vi.mocked(getRelationships).mockImplementation(async ({ offset }) => {
      if (offset) throw new Error("Next page failed");
      return firstPage;
    });
    const component = await render(
      <LineageMetadataFilterList lineageMetadataKey="owner" selectedId={null} onSelect={vi.fn()} />
    );
    await expect
      .element(component.getByRole("option", { name: "Group 0", exact: true }))
      .toBeVisible();

    // WHEN
    component.getByRole("listbox", { name: "Owners" }).element().scrollTo({ top: 100_000 });
    await expect
      .poll(() => vi.mocked(getRelationships).mock.calls.some(([params]) => params.offset))
      .toBe(true);
    // The failure shows nothing to wait for, so the test waits for the render that follows it.
    await new Promise((resolve) => setTimeout(resolve, RENDER_AFTER_FAILURE_MS));

    // THEN
    await expect
      .element(component.getByRole("option", { name: "Group 0", exact: true }))
      .toBeInTheDocument();
    await expect.element(component.getByText("Next page failed")).not.toBeInTheDocument();
  });

  it("loads the owners after the first page when the list is scrolled to its end", async () => {
    // GIVEN
    const PAGE_SIZE = 40;
    const firstPage = Array.from({ length: PAGE_SIZE }, (_, index) =>
      generateRelationshipNode({
        id: `group-${index}`,
        display_label: `Group ${index}`,
        __typename: "CoreAccountGroup",
      })
    );
    vi.mocked(getObjectsCount).mockResolvedValue(PAGE_SIZE + 1);
    vi.mocked(getRelationships).mockImplementation(async ({ offset }) =>
      offset ? [SECURITY] : firstPage
    );
    const component = await render(
      <LineageMetadataFilterList lineageMetadataKey="owner" selectedId={null} onSelect={vi.fn()} />
    );
    await expect
      .element(component.getByRole("option", { name: "Group 0", exact: true }))
      .toBeVisible();

    // WHEN
    component.getByRole("listbox", { name: "Owners" }).element().scrollTo({ top: 100_000 });

    // THEN
    await expect.element(component.getByRole("option", { name: "Security" })).toBeInTheDocument();
    expect(vi.mocked(getRelationships)).toHaveBeenLastCalledWith(
      expect.objectContaining({ peer: "LineageOwner", offset: PAGE_SIZE })
    );
  });
});
