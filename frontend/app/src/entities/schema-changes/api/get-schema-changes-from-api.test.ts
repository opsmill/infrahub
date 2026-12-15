import { beforeEach, describe, expect, test, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import { getSchemaChangesFromApi } from "./get-schema-changes-from-api";

// The module builds its query with gql.tada's tag, so only the transport is stubbed.
vi.mock("@/shared/api/graphql/client", async () => ({
  graphql: (await import("gql.tada")).graphql,
  graphqlClient: { query: vi.fn() },
}));

describe("getSchemaChangesFromApi", () => {
  const mockQuery = vi.mocked(graphqlClient.query);

  beforeEach(() => {
    mockQuery.mockReset();
    mockQuery.mockResolvedValue({ data: undefined } as Awaited<ReturnType<typeof mockQuery>>);
  });

  test("reads every status but failed, and the staged schema change first on the first page", async () => {
    // WHEN
    await getSchemaChangesFromApi({
      branchName: "feature",
      limit: 20,
      offset: 0,
      includeStaged: true,
    });

    // THEN
    expect(mockQuery.mock.lastCall?.[0].variables).toEqual({
      limit: 20,
      offset: 0,
      status: ["APPLIED", "RUNNING", "STAGED"],
      withStaged: true,
    });
  });

  test("leaves the staged schema change out of the page, of its count and of the first page", async () => {
    // WHEN
    await getSchemaChangesFromApi({
      branchName: "feature",
      limit: 20,
      offset: 0,
      includeStaged: false,
    });

    // THEN
    expect(mockQuery.mock.lastCall?.[0].variables).toEqual({
      limit: 20,
      offset: 0,
      status: ["APPLIED", "RUNNING"],
      withStaged: false,
    });
  });
});
