import { beforeEach, describe, expect, test, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import { getSchemaChangesToMergeFromApi } from "./get-schema-changes-to-merge-from-api";

// The module builds its query with gql.tada's tag, so only the transport is stubbed.
vi.mock("@/shared/api/graphql/client", async () => ({
  graphql: (await import("gql.tada")).graphql,
  graphqlClient: { query: vi.fn() },
}));

describe("getSchemaChangesToMergeFromApi", () => {
  const mockQuery = vi.mocked(graphqlClient.query);

  beforeEach(() => {
    mockQuery.mockReset();
    mockQuery.mockResolvedValue({ data: undefined } as Awaited<ReturnType<typeof mockQuery>>);
  });

  test("leaves the staged and the failed schema changes out of the page and of its count", async () => {
    // GIVEN
    const params = { branchName: "feature", limit: 20, offset: 0 };

    // WHEN
    await getSchemaChangesToMergeFromApi(params);

    // THEN
    expect(mockQuery.mock.lastCall?.[0].variables).toEqual({
      limit: 20,
      offset: 0,
      status: ["APPLIED", "RUNNING"],
    });
  });
});
