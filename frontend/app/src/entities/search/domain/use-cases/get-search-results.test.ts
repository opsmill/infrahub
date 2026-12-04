import { afterEach, describe, expect, test, vi } from "vitest";

import { getSearchResults } from "@/entities/search/domain/use-cases/get-search-results";

const { getSearchResultsFirstBatchFromApi, getSearchResultsNextBatchFromApi } = vi.hoisted(() => ({
  getSearchResultsFirstBatchFromApi: vi.fn(),
  getSearchResultsNextBatchFromApi: vi.fn(),
}));

vi.mock("@/entities/search/api/get-search-results-from-api", () => ({
  getSearchResultsFirstBatchFromApi,
  getSearchResultsNextBatchFromApi,
}));

const nodes = (count: number) =>
  Array.from({ length: count }, (_, index) => ({
    node: { id: `id-${index}`, kind: "InfraDevice" },
  }));

const prefix = { node: { id: "prefix-1", kind: "IpamIPPrefix" } };

const params = { branchName: "main", search: "10.0.0.1", caseSensitive: false, limit: 2 };

describe("getSearchResults", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("asks for the parent prefixes with the first batch, and one row more than the limit", async () => {
    // GIVEN
    getSearchResultsFirstBatchFromApi.mockResolvedValue({
      data: { InfrahubSearchAnywhere: { edges: nodes(3), parent_prefixes: [prefix] } },
    });

    // WHEN
    const result = await getSearchResults({ ...params, offset: 0 });

    // THEN
    expect(getSearchResultsFirstBatchFromApi).toHaveBeenCalledWith({
      branchName: "main",
      search: "10.0.0.1",
      caseSensitive: false,
      limit: 3,
    });
    expect(getSearchResultsNextBatchFromApi).not.toHaveBeenCalled();
    expect(result).toEqual({
      matchingObjects: [
        { id: "id-0", kind: "InfraDevice" },
        { id: "id-1", kind: "InfraDevice" },
      ],
      hasMore: true,
      parentPrefixes: [{ id: "prefix-1", kind: "IpamIPPrefix" }],
    });
  });

  test("asks for the next batch from its offset, without the parent prefixes", async () => {
    // GIVEN
    // The prefixes in the response check that a next batch ignores them.
    getSearchResultsNextBatchFromApi.mockResolvedValue({
      data: { InfrahubSearchAnywhere: { edges: nodes(2), parent_prefixes: [prefix] } },
    });

    // WHEN
    const result = await getSearchResults({ ...params, offset: 30 });

    // THEN
    expect(getSearchResultsNextBatchFromApi).toHaveBeenCalledWith(
      expect.objectContaining({ offset: 30, limit: 3 })
    );
    expect(getSearchResultsFirstBatchFromApi).not.toHaveBeenCalled();
    expect(result.hasMore).toBe(false);
    expect(result.parentPrefixes).toBeNull();
  });
});
