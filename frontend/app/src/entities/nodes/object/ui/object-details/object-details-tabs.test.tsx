import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { getRepositoryCommitsFromApi } from "@/entities/repository/api/get-repository-commits-from-api";
import {
  GENERIC_REPOSITORY_KIND,
  REPOSITORY_KIND,
} from "@/entities/repository/domain/model/repository";

import { render } from "../../../../../../tests/components/render";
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
vi.mock("@/entities/nodes/relationships/ui/queries/get-relationship-count.query", () => ({
  useGetRelationshipCount: () => ({ isPending: false, data: 0 }),
}));

const renderTabs = (kind: string, inheritFrom: string[]) => {
  const objectSchema = generateNodeSchema({ kind, inherit_from: inheritFrom, relationships: [] });
  const objectData: NodeObject = { id: "object-1", __typename: kind };
  return render(<ObjectDetailsTabs objectSchema={objectSchema} objectData={objectData} />);
};

describe("ObjectDetailsTabs", () => {
  beforeEach(() => {
    vi.mocked(getRepositoryCommitsFromApi).mockResolvedValue(
      generateCommitsApiResult(generateInSyncCommitsResponse())
    );
  });

  afterEach(() => {
    vi.resetAllMocks();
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
    await expect.element(component.getByRole("link", { name: "Overview" })).toBeVisible();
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
    const overviewTab = component.getByRole("link", { name: "Overview" }).element();
    expect(scrollBar.getBoundingClientRect().top).toBeGreaterThanOrEqual(
      overviewTab.getBoundingClientRect().bottom
    );
  });

  test("shows no horizontal scroll bar when the tabs fit", async () => {
    // WHEN
    const component = await renderTabs("BuiltinTag", []);

    // THEN
    await expect.element(component.getByRole("link", { name: "Overview" })).toBeVisible();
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
    await expect.element(component.getByRole("link", { name: "Overview" })).toBeVisible();
    expect(component.getByRole("link", { name: /^Commits/ }).query()).toBeNull();
    expect(getRepositoryCommitsFromApi).not.toHaveBeenCalled();
  });
});
