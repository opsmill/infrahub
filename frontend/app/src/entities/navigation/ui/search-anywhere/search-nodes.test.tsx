import { Command } from "cmdk";
import { afterAll, afterEach, beforeAll, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import type { InfiniteTriggerProps } from "@/shared/components/utils/infinite-trigger";
import { store } from "@/shared/stores";

import { getSearchResultObjectsFromApi } from "@/entities/navigation/api/get-search-result-objects-from-api";
import { searchAnywhereFromApi } from "@/entities/navigation/api/search-from-api";
import type { ObjectResult } from "@/entities/navigation/domain/use-cases/search-anywhere";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../tests/components/render";
import { generateNodeSchema } from "../../../../../tests/fake/schema";
import { SearchNodes } from "./search-nodes";

vi.mock("@/entities/navigation/api/search-from-api");
vi.mock("@/entities/navigation/api/get-search-result-objects-from-api");
// Renders the load trigger as a button so the test decides when more results load.
vi.mock("@/shared/components/utils/infinite-trigger", () => ({
  InfiniteTrigger: ({ hasNextPage, onLoadMore }: InfiniteTriggerProps) =>
    hasNextPage && (
      <button type="button" onClick={onLoadMore}>
        Load more
      </button>
    ),
}));

const searchApi = vi.mocked(searchAnywhereFromApi);
const objectsApi = vi.mocked(getSearchResultObjectsFromApi);

type ObjectsApiParams = Parameters<typeof getSearchResultObjectsFromApi>[0];

const TAG = "BuiltinTag";
const DEVICE = "InfraDevice";

const tag = (index: number): ObjectResult => ({ id: `tag-${index}`, kind: TAG });
const device = (index: number): ObjectResult => ({ id: `device-${index}`, kind: DEVICE });

const alternateTagsAndDevices = (count: number) =>
  Array.from({ length: count }, (_, index) =>
    index % 2 === 0 ? tag(index / 2 + 1) : device((index + 1) / 2)
  );

const toNode = (kind: string, id: string) => ({
  node: { id, display_label: id, hfid: null, __typename: kind },
});

const searchMatches = (matches: ObjectResult[]) =>
  searchApi.mockImplementation(async ({ limit }) => ({
    data: {
      InfrahubSearchAnywhere: {
        edges: matches.slice(0, limit).map((node) => ({ node })),
        parent_prefixes: null,
      },
    },
  }));

const sendEveryNode = async ({ objectKind, objectIds }: ObjectsApiParams) => ({
  data: { [objectKind]: { edges: objectIds.map((id) => toNode(objectKind, id)) } },
});

const renderSearchFor = async (search: string) => {
  const component = await render(
    <Command shouldFilter={false}>
      <Command.Input aria-label="Search" />
      <Command.List>
        <SearchNodes />
      </Command.List>
    </Command>
  );
  await component.getByRole("combobox", { name: "Search" }).fill(search);

  const rows = component.getByRole("group", { name: /^Objects/ }).getByRole("option");
  return { component, rows };
};

const initialNodeSchemas = store.get(nodeSchemasAtom);

describe("SearchNodes", () => {
  beforeAll(() => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: TAG }),
      generateNodeSchema({ kind: DEVICE, name: "Device", namespace: "Infra", label: "Device" }),
    ]);
  });

  afterAll(() => {
    store.set(nodeSchemasAtom, initialNodeSchemas);
  });

  afterEach(async () => {
    await cleanup();
    vi.resetAllMocks();
  });

  test("loads the first rows with one request for each kind", async () => {
    // GIVEN
    searchMatches(alternateTagsAndDevices(6));
    objectsApi.mockImplementation(sendEveryNode);

    // WHEN
    const { rows } = await renderSearchFor("atl");

    // THEN
    await expect
      .poll(() => rows.elements().map(getRowLabel))
      .toEqual(["tag-1", "device-1", "tag-2", "device-2", "tag-3", "device-3"]);
    expect(objectsApi).toHaveBeenCalledTimes(2);
    expect(objectsApi).toHaveBeenCalledWith(
      expect.objectContaining({ objectKind: TAG, objectIds: ["tag-1", "tag-2", "tag-3"] })
    );
    expect(objectsApi).toHaveBeenCalledWith(
      expect.objectContaining({
        objectKind: DEVICE,
        objectIds: ["device-1", "device-2", "device-3"],
      })
    );
  });

  test("requests only the new rows when the user loads more results", async () => {
    // GIVEN
    const matches = alternateTagsAndDevices(24);
    const matchIds = matches.map(({ id }) => id);
    searchMatches(matches);
    objectsApi.mockImplementation(sendEveryNode);
    const { component, rows } = await renderSearchFor("atl");
    await expect.poll(() => rows.elements().map(getRowLabel)).toEqual(matchIds.slice(0, 20));
    const requestsForFirstRows = objectsApi.mock.calls.length;

    // WHEN
    await component.getByRole("button", { name: "Load more" }).click();

    // THEN
    await expect.poll(() => rows.elements().map(getRowLabel)).toEqual(matchIds);
    expect(requestsForFirstRows).toBe(2);
    const requestsForNewRows = objectsApi.mock.calls.slice(requestsForFirstRows);
    expect(requestsForNewRows).toHaveLength(2);
    expect(requestsForNewRows.map(([params]) => params)).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ objectKind: TAG, objectIds: ["tag-11", "tag-12"] }),
        expect.objectContaining({ objectKind: DEVICE, objectIds: ["device-11", "device-12"] }),
      ])
    );
  });

  test("hides the rows of a kind whose request fails and lists the rows of the other kind", async () => {
    // GIVEN
    searchMatches([tag(1), device(1), tag(2), device(2)]);
    objectsApi.mockImplementation((params) =>
      params.objectKind === TAG
        ? Promise.reject(new Error("Permission denied"))
        : sendEveryNode(params)
    );

    // WHEN
    const { rows } = await renderSearchFor("atl");

    // THEN
    await expect.poll(() => rows.elements().map(getRowLabel)).toEqual(["device-1", "device-2"]);
  });

  test("hides the row whose node the response lacks and lists the other rows of its kind", async () => {
    // GIVEN
    searchMatches([tag(1), tag(2), tag(3)]);
    objectsApi.mockResolvedValue({
      data: { [TAG]: { edges: [toNode(TAG, "tag-1"), toNode(TAG, "tag-3")] } },
    });

    // WHEN
    const { rows } = await renderSearchFor("atl");

    // THEN
    await expect.poll(() => rows.elements().map(getRowLabel)).toEqual(["tag-1", "tag-3"]);
  });

  test("hides a row whose kind has no schema and sends no request for it", async () => {
    // GIVEN
    searchMatches([tag(1), { id: "widget-1", kind: "TestWidget" }, tag(2)]);
    objectsApi.mockImplementation(sendEveryNode);

    // WHEN
    const { rows } = await renderSearchFor("atl");

    // THEN
    await expect.poll(() => rows.elements().map(getRowLabel)).toEqual(["tag-1", "tag-2"]);
    expect(objectsApi).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ objectKind: TAG, objectIds: ["tag-1", "tag-2"] })
    );
  });
});

// The text of a loaded row starts with the label of its node, and a row that is still loading has no text.
function getRowLabel(row: Element) {
  return row.textContent?.match(/^(tag|device)-\d+/)?.[0];
}
