import { beforeEach, describe, expect, it, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import { getRelationshipLineageMetadataFromApi } from "./get-relationship-lineage-metadata-from-api";

vi.mock("@/shared/api/graphql/client", () => ({
  graphql: (query: string) => query,
  graphqlClient: { query: vi.fn() },
}));

describe("getRelationshipLineageMetadataFromApi", () => {
  const mockQuery = vi.mocked(graphqlClient.query);
  const atDate = new Date("2026-12-01T10:00:00Z");

  beforeEach(() => {
    mockQuery.mockReset();
    mockQuery.mockResolvedValue({ data: {} });
  });

  it("asks for the node by its ID, on the given branch and date", async () => {
    // WHEN
    await getRelationshipLineageMetadataFromApi({
      objectKind: "InfraDevice",
      objectId: "device-1",
      relationshipName: "interfaces",
      branchName: "feature",
      atDate,
    });

    // THEN
    expect(mockQuery).toHaveBeenCalledWith(
      expect.objectContaining({
        variables: { ids: ["device-1"] },
        context: { branch: "feature", date: atDate },
      })
    );
  });

  it("selects the owners and the sources of the relationship, without its peers", async () => {
    // WHEN
    await getRelationshipLineageMetadataFromApi({
      objectKind: "InfraDevice",
      objectId: "device-1",
      relationshipName: "interfaces",
      branchName: "main",
      atDate: null,
    });

    // THEN
    const query = String(mockQuery.mock.calls[0]?.[0].query);
    expect(query).toContain("($ids: [ID])");
    expect(query).toContain("InfraDevice (ids: $ids)");
    expect(query).toMatch(/interfaces\s*\{\s*ownership\s*\{/);
    expect(query).toMatch(
      /ownership\s*\{\s*origin\s+origin_node\s*\{[^}]*is_deleted[^}]*\}\s*owners\s*\{/
    );
    expect(query).toMatch(/sources\s*\{\s*id\s+kind\s+display_label\s+hfid\s+is_deleted\s*\}/);
    expect(query.slice(query.lastIndexOf("interfaces"))).not.toContain("edges");
  });
});
