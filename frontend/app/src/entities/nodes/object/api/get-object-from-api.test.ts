import { beforeEach, describe, expect, it, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import { getObjectFromApi } from "./get-object-from-api";

vi.mock("@/shared/api/graphql/client", () => ({
  graphql: (query: string) => query,
  graphqlClient: { query: vi.fn() },
}));

describe("getObjectFromApi", () => {
  const mockQuery = vi.mocked(graphqlClient.query);

  beforeEach(() => {
    mockQuery.mockReset();
    mockQuery.mockResolvedValue({ data: {} });
  });

  it("asks for the permissions of every field of the node in the same request", async () => {
    // GIVEN
    const params = {
      schemaKind: "InfraDevice",
      objectId: "device-1",
      attributes: [],
      relationships: [],
      branchName: "main",
      atDate: null,
    };

    // WHEN
    await getObjectFromApi(params);

    // THEN
    const query = String(mockQuery.mock.calls[0]?.[0].query);
    expect(query).toMatch(
      /node_metadata\s*\{\s*permissions\s*\{\s*fields\s*\{\s*field\s+update\s*\}\s*\}\s*\}/
    );
  });
});
