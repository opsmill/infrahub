import { afterEach, describe, expect, test, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import { generateAttributeSchema, generateRelationshipSchema } from "../../../../tests/fake/schema";
import { getSearchResultObjectsFromApi } from "./get-search-result-objects-from-api";

// The module under test builds its query with the `graphql` tag; the identity keeps the query text readable.
vi.mock("@/shared/api/graphql/client", () => ({
  graphql: (query: string) => query,
  graphqlClient: { query: vi.fn() },
}));

describe("getSearchResultObjectsFromApi", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  test("reads several nodes of one kind with one query that takes the ids as a variable", async () => {
    // GIVEN
    const atDate = new Date("2026-01-01T00:00:00Z");
    vi.mocked(graphqlClient.query).mockResolvedValue({ data: {} });

    // WHEN
    await getSearchResultObjectsFromApi({
      objectKind: "InfraDevice",
      objectIds: ["device-1", "device-2"],
      attributes: [generateAttributeSchema({ name: "description" })],
      relationships: [generateRelationshipSchema({ name: "site", cardinality: "one" })],
      branchName: "main",
      atDate,
    });

    // THEN
    const [{ query, variables, context }] = vi.mocked(graphqlClient.query).mock.calls[0]!;
    expect(query).toContain("query GetSearchResultObjectsInfraDevice ($ids: [ID])");
    expect(query).toContain("InfraDevice (ids: $ids)");
    expect(query).toContain("description {");
    expect(query).toContain("site {");
    expect(variables).toEqual({ ids: ["device-1", "device-2"] });
    expect(context).toEqual({ branch: "main", date: atDate });
  });
});
