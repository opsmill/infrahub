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
    // GIVEN
    const params = { branchName: "feature", limit: 20, offset: 0 };

    // WHEN
    await getSchemaChangesFromApi({ ...params, scope: "BRANCH" });

    // THEN
    expect(mockQuery.mock.lastCall?.[0].variables).toEqual({
      limit: 20,
      offset: 0,
      status: ["APPLIED", "RUNNING", "STAGED"],
      withStaged: true,
    });
  });

  test("reads the staged schema change on the first page only", async () => {
    // GIVEN
    const params = { branchName: "feature", limit: 20, offset: 20 };

    // WHEN
    await getSchemaChangesFromApi({ ...params, scope: "BRANCH" });

    // THEN
    expect(mockQuery.mock.lastCall?.[0].variables).toMatchObject({ withStaged: false });
  });
  test("leaves the staged and the failed schema changes out of the page and of its count", async () => {
    // GIVEN
    const params = { branchName: "feature", limit: 20, offset: 0 };

    // WHEN
    await getSchemaChangesFromApi({ ...params, scope: "MERGE" });

    // THEN
    expect(mockQuery.mock.lastCall?.[0].variables).toEqual({
      limit: 20,
      offset: 0,
      status: ["APPLIED"],
      withStaged: false,
    });
  });
});
