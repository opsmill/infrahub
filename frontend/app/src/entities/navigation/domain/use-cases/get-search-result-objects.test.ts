import { afterEach, describe, expect, test, vi } from "vitest";

import { getSearchResultObjectsFromApi } from "@/entities/navigation/api/get-search-result-objects-from-api";
import { getSearchResultObjects } from "@/entities/navigation/domain/use-cases/get-search-result-objects";

import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../../tests/fake/schema";

vi.mock("@/entities/navigation/api/get-search-result-objects-from-api");

const name = generateAttributeSchema({ name: "name" });
const site = generateRelationshipSchema({ name: "site", cardinality: "one" });
const interfaces = generateRelationshipSchema({ name: "interfaces", cardinality: "many" });
const deviceSchema = generateNodeSchema({
  kind: "InfraDevice",
  attributes: [name],
  relationships: [site, interfaces],
});

const params = {
  branchName: "main",
  objectKind: "InfraDevice",
  objectSchema: deviceSchema,
  objectIds: ["device-1", "device-2"],
};

describe("getSearchResultObjects", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("reads every id in one request, with the relationships of cardinality one only", async () => {
    // GIVEN
    vi.mocked(getSearchResultObjectsFromApi).mockResolvedValue({ data: {} });

    // WHEN
    await getSearchResultObjects(params);

    // THEN
    expect(getSearchResultObjectsFromApi).toHaveBeenCalledExactlyOnceWith({
      branchName: "main",
      atDate: undefined,
      objectKind: "InfraDevice",
      objectIds: ["device-1", "device-2"],
      attributes: [name],
      relationships: [site],
    });
  });

  test("returns the nodes the API sends", async () => {
    // GIVEN
    const device = { id: "device-2", __typename: "InfraDevice" };
    vi.mocked(getSearchResultObjectsFromApi).mockResolvedValue({
      data: { InfraDevice: { edges: [{ node: device }] } },
    });

    // WHEN
    const objects = await getSearchResultObjects(params);

    // THEN
    expect(objects).toEqual([device]);
  });

  test("returns no node when the API sends nothing for the kind", async () => {
    // GIVEN
    vi.mocked(getSearchResultObjectsFromApi).mockResolvedValue({ data: {} });

    // WHEN
    const objects = await getSearchResultObjects(params);

    // THEN
    expect(objects).toEqual([]);
  });
});
