import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { Locator } from "vitest/browser";

import { store } from "@/shared/stores";

import type { LineageMetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import { generateNodeCore } from "../../../../../../tests/fake/node";
import { generateNodeSchema } from "../../../../../../tests/fake/schema";
import { TargetLineageMetadataDisclosure } from "./target-lineage-metadata-disclosure";
import type {
  TargetLineageMetadataSummary,
  TargetLineageMetadataValue,
} from "./target-lineage-metadata-summary";

const netops = generateNodeCore();
const security = generateNodeCore({ id: "group-security", display_label: "Security" });
const edgeRepository = generateNodeCore({
  id: "repository-edge",
  display_label: "edge-configuration",
  __typename: "CoreRepository",
});
const coreRepository = generateNodeCore({
  id: "repository-core",
  display_label: "core-configuration",
  __typename: "CoreRepository",
});

const INHERITED: TargetLineageMetadataValue = { status: "inherited" };
const NONE: TargetLineageMetadataValue = { status: "none" };
const set = (nodes: LineageMetadataNodes): TargetLineageMetadataValue => ({
  status: "set",
  nodes,
  count: nodes.nodes.length + nodes.deletedIds.length,
});

const INHERITED_OWNERS_TEXT = "Inherited: same as target object";

const renderDisclosure = (lineage: TargetLineageMetadataSummary) =>
  render(
    <TargetLineageMetadataDisclosure
      label={<span>Target object</span>}
      lineage={lineage}
      inheritedOwnersText={INHERITED_OWNERS_TEXT}
    />
  );

const textsOf = (locator: Locator) => locator.elements().map((element) => element.textContent);

describe("TargetLineageMetadataDisclosure", () => {
  const initialNodeSchemas = store.get(nodeSchemasAtom);

  beforeAll(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccountGroup", name: "AccountGroup", namespace: "Core" }),
      generateNodeSchema({ kind: "CoreRepository", name: "Repository", namespace: "Core" }),
    ]);
  });

  afterAll(() => store.set(nodeSchemasAtom, initialNodeSchemas));

  describe("closed", () => {
    it("counts one given owner and one given source in the singular", async () => {
      // GIVEN
      const lineage = {
        owners: set({ nodes: [netops], deletedIds: [] }),
        sources: set({ nodes: [edgeRepository], deletedIds: [] }),
      };

      // WHEN
      const component = await renderDisclosure(lineage);

      // THEN
      await expect
        .element(
          component.getByRole("button", { name: "Target object Owner 1 Source 1", exact: true })
        )
        .toHaveAttribute("aria-expanded", "false");
    });

    it("counts several given owners and sources in the plural", async () => {
      // GIVEN
      const lineage = {
        owners: set({ nodes: [netops, security], deletedIds: [] }),
        sources: set({ nodes: [edgeRepository, coreRepository], deletedIds: [] }),
      };

      // WHEN
      const component = await renderDisclosure(lineage);

      // THEN
      await expect
        .element(
          component.getByRole("button", { name: "Target object Owners 2 Sources 2", exact: true })
        )
        .toBeVisible();
    });

    it("counts the owners and the sources that were deleted", async () => {
      // GIVEN
      const lineage = {
        owners: set({ nodes: [netops], deletedIds: ["deleted-owner"] }),
        sources: set({ nodes: [], deletedIds: ["deleted-source"] }),
      };

      // WHEN
      const component = await renderDisclosure(lineage);

      // THEN
      await expect
        .element(
          component.getByRole("button", { name: "Target object Owners 2 Source 1", exact: true })
        )
        .toBeVisible();
    });

    it("shows zero for no owner and for no source", async () => {
      // GIVEN
      const lineage = { owners: NONE, sources: NONE };

      // WHEN
      const component = await renderDisclosure(lineage);

      // THEN
      await expect
        .element(
          component.getByRole("button", { name: "Target object Owner 0 Source 0", exact: true })
        )
        .toBeVisible();
    });

    it("says that the owners are inherited when none is given", async () => {
      // GIVEN
      const lineage = { owners: INHERITED, sources: NONE };

      // WHEN
      const component = await renderDisclosure(lineage);

      // THEN
      await expect
        .element(
          component.getByRole("button", {
            name: "Target object Owner inherited Source 0",
            exact: true,
          })
        )
        .toBeVisible();
    });

    it("hides the names of the given owners and sources", async () => {
      // GIVEN
      const lineage = {
        owners: set({ nodes: [netops], deletedIds: [] }),
        sources: set({ nodes: [edgeRepository], deletedIds: [] }),
      };

      // WHEN
      const component = await renderDisclosure(lineage);

      // THEN
      await expect.element(component.getByRole("button")).toBeVisible();
      await expect.element(component.getByRole("link", { name: "NetOps" })).not.toBeInTheDocument();
      await expect
        .element(component.getByRole("link", { name: "edge-configuration" }))
        .not.toBeInTheDocument();
    });
  });

  describe("open", () => {
    it("links each given owner and source to its details page", async () => {
      // GIVEN
      const component = await renderDisclosure({
        owners: set({ nodes: [netops, security], deletedIds: [] }),
        sources: set({ nodes: [edgeRepository], deletedIds: [] }),
      });

      // WHEN
      await component.getByRole("button").click();

      // THEN
      await expect
        .element(component.getByRole("link", { name: "NetOps" }))
        .toHaveAttribute("href", getObjectDetailsUrl("CoreAccountGroup", "group-netops"));
      await expect
        .element(component.getByRole("link", { name: "Security" }))
        .toHaveAttribute("href", getObjectDetailsUrl("CoreAccountGroup", "group-security"));
      await expect
        .element(component.getByRole("link", { name: "edge-configuration" }))
        .toHaveAttribute("href", getObjectDetailsUrl("CoreRepository", "repository-edge"));
    });

    it("names each column after the count of what is given", async () => {
      // GIVEN
      const component = await renderDisclosure({
        owners: set({ nodes: [netops, security], deletedIds: [] }),
        sources: set({ nodes: [edgeRepository], deletedIds: [] }),
      });

      // WHEN
      await component.getByRole("button").click();

      // THEN
      await expect.element(component.getByRole("term").first()).toBeVisible();
      expect(textsOf(component.getByRole("term"))).toEqual(["Owners", "Source"]);
    });

    it("says how many given owners and sources were deleted", async () => {
      // GIVEN
      const component = await renderDisclosure({
        owners: set({ nodes: [netops], deletedIds: ["deleted-owner-1", "deleted-owner-2"] }),
        sources: set({ nodes: [], deletedIds: ["deleted-source"] }),
      });

      // WHEN
      await component.getByRole("button").click();

      // THEN
      await expect.element(component.getByRole("definition").first()).toBeVisible();
      expect(textsOf(component.getByRole("definition"))).toEqual([
        "NetOps2 deleted owners",
        "1 deleted source",
      ]);
    });

    it("says None for no owner and for no source", async () => {
      // GIVEN
      const component = await renderDisclosure({ owners: NONE, sources: NONE });

      // WHEN
      await component.getByRole("button").click();

      // THEN
      await expect.element(component.getByRole("definition").first()).toBeVisible();
      expect(textsOf(component.getByRole("definition"))).toEqual(["None", "None"]);
    });

    it("scrolls a long list of owners instead of growing with it", async () => {
      // GIVEN
      const twentyOwners = Array.from({ length: 20 }, (_, index) =>
        generateNodeCore({ id: `group-${index}`, display_label: `Group ${index}` })
      );
      const component = await renderDisclosure({
        owners: set({ nodes: twentyOwners, deletedIds: [] }),
        sources: NONE,
      });

      // WHEN
      await component.getByRole("button").click();

      // THEN
      await expect
        .element(component.getByRole("link", { name: "Group 0", exact: true }))
        .toBeVisible();
      const ownerList = component.getByRole("list").element();
      expect(ownerList.scrollHeight).toBeGreaterThan(ownerList.clientHeight);
    });

    it("says what the nodes inherit when no owner is given", async () => {
      // GIVEN
      const component = await renderDisclosure({ owners: INHERITED, sources: NONE });

      // WHEN
      await component.getByRole("button").click();

      // THEN
      await expect.element(component.getByRole("definition").first()).toBeVisible();
      expect(textsOf(component.getByRole("definition"))).toEqual([INHERITED_OWNERS_TEXT, "None"]);
    });
  });
});
