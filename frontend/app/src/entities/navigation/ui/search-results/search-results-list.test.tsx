import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { afterAll, afterEach, beforeAll, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { getSearchResultObjectsFromApi } from "@/entities/navigation/api/get-search-result-objects-from-api";
import { searchAnywhereFromApi } from "@/entities/navigation/api/search-from-api";
import type { ObjectResult } from "@/entities/navigation/domain/use-cases/search-anywhere";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../tests/components/render";
import { generateNodeSchema } from "../../../../../tests/fake/schema";
import { SearchResultsList } from "./search-results-list";

vi.mock("@/entities/navigation/api/search-from-api");
vi.mock("@/entities/navigation/api/get-search-result-objects-from-api");

const searchApi = vi.mocked(searchAnywhereFromApi);
const objectsApi = vi.mocked(getSearchResultObjectsFromApi);

type ObjectsApiParams = Parameters<typeof getSearchResultObjectsFromApi>[0];

const TAG = "BuiltinTag";
const DEVICE = "InfraDevice";

const tag = (index: number): ObjectResult => ({ id: `tag-${index}`, kind: TAG });
const device = (index: number): ObjectResult => ({ id: `device-${index}`, kind: DEVICE });

const toNode = (kind: string, id: string, label = id) => ({
  node: { id, display_label: label, hfid: null, __typename: kind },
});

const searchReturns = (matches: ObjectResult[]) =>
  searchApi.mockResolvedValue({
    data: {
      InfrahubSearchAnywhere: { edges: matches.map((node) => ({ node })), parent_prefixes: null },
    },
  });

const sendEveryNode = async ({ objectKind, objectIds }: ObjectsApiParams) => ({
  data: { [objectKind]: { edges: objectIds.map((id) => toNode(objectKind, id)) } },
});

let queryClient: QueryClient;

function CaptureQueryClient() {
  queryClient = useQueryClient();
  return null;
}

const renderList = () =>
  render(
    <>
      <CaptureQueryClient />
      <SearchResultsList search="atl" caseSensitive={false} page={1} onPageChange={() => {}} />
    </>
  );

const initialNodeSchemas = store.get(nodeSchemasAtom);

describe("SearchResultsList", () => {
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

  test("loads the rows of a page with one request for each kind", async () => {
    // GIVEN
    searchReturns([tag(1), device(1), tag(2), device(2), tag(3)]);
    objectsApi.mockImplementation(sendEveryNode);

    // WHEN
    const component = await renderList();

    // THEN
    await expect.element(component.getByRole("link", { name: /^tag-3 / })).toBeVisible();
    await expect.element(component.getByRole("link", { name: /^device-2 / })).toBeVisible();
    expect(component.getByRole("link").elements().map(getHref)).toEqual([
      "/objects/BuiltinTag/tag-1",
      "/objects/InfraDevice/device-1",
      "/objects/BuiltinTag/tag-2",
      "/objects/InfraDevice/device-2",
      "/objects/BuiltinTag/tag-3",
    ]);
    expect(objectsApi).toHaveBeenCalledTimes(2);
    expect(objectsApi).toHaveBeenCalledWith(
      expect.objectContaining({ objectKind: TAG, objectIds: ["tag-1", "tag-2", "tag-3"] })
    );
    expect(objectsApi).toHaveBeenCalledWith(
      expect.objectContaining({ objectKind: DEVICE, objectIds: ["device-1", "device-2"] })
    );
  });

  test("names the rows of a kind whose request fails and lists the rows of the other kind", async () => {
    // GIVEN
    searchReturns([tag(1), device(1), device(2)]);
    objectsApi.mockImplementation((params) =>
      params.objectKind === DEVICE
        ? Promise.reject(new Error("Permission denied"))
        : sendEveryNode(params)
    );

    // WHEN
    const component = await renderList();

    // THEN
    await expect.element(component.getByText("Could not load Device device-1.")).toBeVisible();
    await expect.element(component.getByText("Could not load Device device-2.")).toBeVisible();
    await expect
      .element(component.getByRole("link", { name: /^tag-1 / }))
      .toHaveAttribute("href", "/objects/BuiltinTag/tag-1");
  });

  test("names the row whose node the response lacks and lists the other rows of its kind", async () => {
    // GIVEN
    searchReturns([tag(1), tag(2), tag(3)]);
    objectsApi.mockResolvedValue({
      data: { [TAG]: { edges: [toNode(TAG, "tag-1"), toNode(TAG, "tag-3")] } },
    });

    // WHEN
    const component = await renderList();

    // THEN
    await expect.element(component.getByText("Could not load Tag tag-2.")).toBeVisible();
    await expect.element(component.getByRole("link", { name: /^tag-1 / })).toBeVisible();
    await expect.element(component.getByRole("link", { name: /^tag-3 / })).toBeVisible();
  });

  test("hides a row whose kind has no schema and sends no request for it", async () => {
    // GIVEN
    searchReturns([tag(1), { id: "widget-1", kind: "TestWidget" }]);
    objectsApi.mockImplementation(sendEveryNode);

    // WHEN
    const component = await renderList();

    // THEN
    await expect.element(component.getByRole("link", { name: /^tag-1 / })).toBeVisible();
    expect(component.getByRole("listitem").elements()).toHaveLength(1);
    expect(objectsApi).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ objectKind: TAG, objectIds: ["tag-1"] })
    );
  });

  test("loads the rows again with one request when the object queries are invalidated", async () => {
    // GIVEN
    searchReturns([tag(1), tag(2)]);
    objectsApi.mockImplementationOnce(sendEveryNode).mockResolvedValueOnce({
      data: { [TAG]: { edges: [toNode(TAG, "tag-1", "renamed"), toNode(TAG, "tag-2")] } },
    });
    const component = await renderList();
    await expect.element(component.getByRole("link", { name: /^tag-1 / })).toBeVisible();

    // WHEN
    await queryClient.invalidateQueries({ queryKey: objectQueryKeys.all });

    // THEN
    await expect
      .element(component.getByRole("link", { name: /^renamed / }))
      .toHaveAttribute("href", "/objects/BuiltinTag/tag-1");
    expect(objectsApi).toHaveBeenCalledTimes(2);
  });

  test("keeps the loaded rows without a request when the window gets the focus back", async () => {
    // GIVEN
    searchReturns([tag(1), tag(2)]);
    objectsApi.mockImplementation(sendEveryNode);
    const component = await renderList();
    await expect.element(component.getByRole("link", { name: /^tag-2 / })).toBeVisible();
    await queryClient.invalidateQueries({ queryKey: objectQueryKeys.all, refetchType: "none" });

    // WHEN
    queryClient.getQueryCache().onFocus();

    // THEN
    expect(queryClient.isFetching()).toBe(0);
    expect(objectsApi).toHaveBeenCalledTimes(1);
  });
});

function getHref(link: Element) {
  return link.getAttribute("href");
}
