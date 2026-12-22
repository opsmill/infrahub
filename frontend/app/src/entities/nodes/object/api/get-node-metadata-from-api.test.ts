import { beforeEach, describe, expect, it, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import { getNodeMetadataFromApi } from "./get-node-metadata-from-api";

vi.mock("@/shared/api/graphql/client", () => ({
  graphql: (query: string) => query,
  graphqlClient: { query: vi.fn() },
}));

describe("getNodeMetadataFromApi", () => {
  const mockQuery = vi.mocked(graphqlClient.query);
  const atDate = new Date("2026-12-01T10:00:00Z");

  beforeEach(() => {
    mockQuery.mockReset();
    mockQuery.mockResolvedValue({ data: {} });
  });

  it("asks for the node by its ID, on the given branch and date", async () => {
    // GIVEN
    const params = {
      objectKind: "InfraDevice",
      objectId: "device-1",
      branchName: "feature",
      atDate,
    };

    // WHEN
    await getNodeMetadataFromApi(params);

    // THEN
    expect(mockQuery).toHaveBeenCalledWith(
      expect.objectContaining({
        variables: { ids: ["device-1"] },
        context: { branch: "feature", date: atDate },
      })
    );
  });

  it("selects the owners, where they come from, and the sources of the kind it is given", async () => {
    // GIVEN
    const params = {
      objectKind: "InfraDevice",
      objectId: "device-1",
      branchName: "main",
      atDate: null,
    };

    // WHEN
    await getNodeMetadataFromApi(params);

    // THEN
    const query = String(mockQuery.mock.calls[0]?.[0].query);
    expect(query).toContain("InfraDevice (ids: $ids)");
    expect(query).toMatch(
      /ownership\s*\{\s*origin\s+origin_node\s*\{[^}]*is_deleted[^}]*\}\s*owners\s*\{/
    );
    expect(query).toMatch(/sources\s*\{\s*id\s+kind\s+display_label\s+hfid\s+is_deleted\s*\}/);
  });
});
