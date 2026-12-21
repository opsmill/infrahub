import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";

import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { getRelationshipLineageMetadata } from "@/entities/nodes/object/domain/use-cases/get-relationship-lineage-metadata";
import { getRepositoryCommitsFromApi } from "@/entities/repository/api/get-repository-commits-from-api";
import {
  GENERIC_REPOSITORY_KIND,
  REPOSITORY_KIND,
} from "@/entities/repository/domain/model/repository";

import { render } from "../../../../../../tests/components/render";
import { generateLineageMetadata } from "../../../../../../tests/fake/node";
import {
  generateCommitsApiResult,
  generateInSyncCommitsResponse,
} from "../../../../../../tests/fake/repository-commit";
import {
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";
import { ObjectDetailsTabs } from "./object-details-tabs";

vi.mock("@/entities/repository/api/get-repository-commits-from-api");
vi.mock("@/entities/nodes/object/domain/use-cases/get-relationship-lineage-metadata");
vi.mock("@/entities/nodes/relationships/ui/queries/get-relationship-count.query", () => ({
  useGetRelationshipCount: () => ({ isPending: false, data: 0 }),
}));

const renderTabs = (kind: string, inheritFrom: string[]) => {
  const objectSchema = generateNodeSchema({ kind, inherit_from: inheritFrom, relationships: [] });
  const objectData: NodeObject = { id: "object-1", __typename: kind };
  return render(<ObjectDetailsTabs objectSchema={objectSchema} objectData={objectData} />);
};

const PROFILE = {
  id: "profile-1",
  display_label: "Edge devices",
  hfid: null,
  __typename: "ProfileInfraDevice",
};
const NETOPS = {
  id: "group-netops",
  display_label: "NetOps",
  hfid: null,
  __typename: "CoreAccountGroup",
};
const REPOSITORY = {
  id: "repository-1",
  display_label: "edge-config",
  hfid: null,
  __typename: "CoreRepository",
};

const renderDeviceTabs = () => {
  const interfaces = generateRelationshipSchema({
    name: "interfaces",
    identifier: "device__interfaces",
    label: "Interfaces",
    kind: "Component",
    cardinality: "many",
  });
  const objectSchema = generateNodeSchema({ kind: "InfraDevice", relationships: [interfaces] });
  const objectData: NodeObject = { id: "device-1", __typename: "InfraDevice" };
  return render(<ObjectDetailsTabs objectSchema={objectSchema} objectData={objectData} />);
};

describe("ObjectDetailsTabs", () => {
  beforeEach(() => {
    vi.mocked(getRepositoryCommitsFromApi).mockResolvedValue(
      generateCommitsApiResult(generateInSyncCommitsResponse())
    );
    vi.mocked(getRelationshipLineageMetadata).mockResolvedValue(
      generateLineageMetadata({
        ownership: {
          status: "has-owners",
          origin: { from: "profile", node: PROFILE },
          owners: { nodes: [NETOPS], deletedIds: [] },
        },
        sources: { nodes: [REPOSITORY], deletedIds: [] },
      })
    );
  });

  afterEach(() => {
    vi.resetAllMocks();
  });

  test("keeps the count in the name of a relationship tab", async () => {
    // WHEN
    const component = await renderDeviceTabs();

    // THEN
    await expect.element(component.getByRole("link", { name: "Interfaces 0" })).toBeVisible();
  });

  test("opens the owners and the sources of a relationship from its tab", async () => {
    // GIVEN
    const component = await renderDeviceTabs();
    await component.getByRole("link", { name: "Interfaces 0" }).hover();

    // WHEN
    await component.getByRole("button", { name: "View Interfaces metadata" }).click();

    // THEN
    const popover = component.getByTestId("metadata-tooltip");
    await expect.element(popover.getByText("Interfaces", { exact: true })).toBeVisible();
    await expect.element(popover.getByRole("button", { name: "NetOps" })).toBeVisible();
    await expect.element(popover.getByRole("link", { name: REPOSITORY.id })).toBeVisible();
    expect(popover.getByRole("button", { name: "Edit" }).query()).toBeNull();
  });

  test("does not load the owners of a relationship until its metadata popover opens", async () => {
    // GIVEN
    const component = await renderDeviceTabs();
    await component.getByRole("link", { name: "Interfaces 0" }).hover();
    const infoButton = component.getByRole("button", { name: "View Interfaces metadata" });
    await expect.element(infoButton).toBeVisible();
    expect(getRelationshipLineageMetadata).not.toHaveBeenCalled();

    // WHEN
    await infoButton.click();

    // THEN
    await expect
      .poll(() => vi.mocked(getRelationshipLineageMetadata).mock.calls)
      .toEqual([
        [expect.objectContaining({ objectId: "device-1", relationshipName: "interfaces" })],
      ]);
  });

  test("keeps the width of a relationship tab when its metadata button shows", async () => {
    // GIVEN
    const component = await renderDeviceTabs();
    const link = component.getByRole("link", { name: "Interfaces 0" });
    await expect.element(link).toBeVisible();
    await userEvent.hover(document.body, { position: { x: 1200, y: 700 } });
    const widthAtRest = link.element().getBoundingClientRect().width;

    // WHEN
    await component.getByRole("button", { name: "View Interfaces metadata" }).hover();

    // THEN
    expect(link.element().getBoundingClientRect().width).toBe(widthAtRest);
  });

  test("shows no metadata button on the Objects tab of a repository", async () => {
    // WHEN
    const component = await renderTabs(REPOSITORY_KIND, [GENERIC_REPOSITORY_KIND]);

    // THEN
    await expect.element(component.getByRole("link", { name: /^Objects/ })).toBeVisible();
    expect(component.getByRole("button", { name: /metadata/ }).query()).toBeNull();
  });

  test("shows the Commits tab for a repository", async () => {
    // WHEN
    const component = await renderTabs(REPOSITORY_KIND, [GENERIC_REPOSITORY_KIND]);

    // THEN
    await expect.element(component.getByRole("link", { name: /^Commits/ })).toBeVisible();
  });

  test("shows a horizontal scroll bar when the tabs do not fit", async () => {
    // GIVEN
    const relationships = Array.from({ length: 10 }, (_, index) =>
      generateRelationshipSchema({
        name: `relationship_${index}`,
        identifier: `relationship_${index}`,
        label: `Relationship number ${index}`,
        kind: "Generic",
        cardinality: "many",
      })
    );
    const objectSchema = generateNodeSchema({ kind: "LocationSite", relationships });
    const objectData: NodeObject = { id: "object-1", __typename: "LocationSite" };

    // WHEN
    const component = await render(
      <div className="w-100">
        <ObjectDetailsTabs objectSchema={objectSchema} objectData={objectData} />
      </div>
    );

    // THEN
    await expect.element(component.getByRole("link", { name: "Details" })).toBeVisible();
    const tabs = component.getByTestId("object-details-tabs").element();
    const viewport = tabs.closest("[data-radix-scroll-area-viewport]")!;
    expect(viewport.scrollWidth).toBeGreaterThan(viewport.clientWidth);

    await expect
      .poll(() => {
        const scrollBar = viewport.parentElement!.querySelector(
          ':scope > [data-orientation="horizontal"]'
        );
        return scrollBar ? getComputedStyle(scrollBar).display : "absent";
      })
      .not.toMatch(/^(none|absent)$/);

    const scrollBar = viewport.parentElement!.querySelector(
      ':scope > [data-orientation="horizontal"]'
    )!;
    const detailsTab = component.getByRole("link", { name: "Details" }).element();
    expect(scrollBar.getBoundingClientRect().top).toBeGreaterThanOrEqual(
      detailsTab.getBoundingClientRect().bottom
    );
  });

  test("shows no horizontal scroll bar when the tabs fit", async () => {
    // WHEN
    const component = await renderTabs("BuiltinTag", []);

    // THEN
    await expect.element(component.getByRole("link", { name: "Details" })).toBeVisible();
    const tabs = component.getByTestId("object-details-tabs").element();
    const viewport = tabs.closest("[data-radix-scroll-area-viewport]")!;
    expect(viewport.scrollWidth).toBeLessThanOrEqual(viewport.clientWidth);
    expect(
      viewport.parentElement!.querySelector(':scope > [data-orientation="horizontal"]')
    ).toBeNull();
  });

  test("shows no Commits tab for an object that is not a repository", async () => {
    // WHEN
    const component = await renderTabs("BuiltinTag", []);

    // THEN
    await expect.element(component.getByRole("link", { name: "Details" })).toBeVisible();
    expect(component.getByRole("link", { name: /^Commits/ }).query()).toBeNull();
    expect(getRepositoryCommitsFromApi).not.toHaveBeenCalled();
  });
});
