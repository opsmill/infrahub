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

  test.each([
    ["BRANCH", ["APPLIED", "RUNNING", "FAILED"]],
    ["MERGE", ["APPLIED"]],
  ] as const)("requests only the history statuses for %s", async (scope, status) => {
    await getSchemaChangesFromApi({ branchName: "feature", limit: 20, offset: 0, scope });

    expect(mockQuery.mock.lastCall?.[0].variables).toEqual({
      limit: 20,
      offset: 0,
      status,
      branchHistory: scope === "BRANCH",
    });
  });
});
