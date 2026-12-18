import { type DocumentNode, print } from "graphql";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import { getCheckDefinitionsTargetingNodeFromApi } from "./get-check-definitions-targeting-node-from-api";

vi.mock("@/shared/api/graphql/client", async (importOriginal) => ({
  ...(await importOriginal()),
  graphqlClient: { query: vi.fn() },
}));

const sentQuery = () =>
  print(vi.mocked(graphqlClient.query).mock.calls[0]![0].query as DocumentNode);

describe("getCheckDefinitionsTargetingNodeFromApi", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(graphqlClient.query).mockResolvedValue({
      data: { CoreCheckDefinition: { edges: [] } },
    } as any);
  });

  it("reads the check definitions with their target group membership of the node", async () => {
    // GIVEN
    const atDate = new Date("2025-01-01T00:00:00Z");

    // WHEN
    await getCheckDefinitionsTargetingNodeFromApi({
      nodeId: "router-a",
      branchName: "branch-1",
      atDate,
    });

    // THEN
    expect(sentQuery()).toContain("query GetCheckDefinitionsTargetingNode($nodeId: ID!)");
    expect(sentQuery()).toContain("CoreCheckDefinition {");
    expect(sentQuery()).toContain("members(ids: [$nodeId])");
    expect(vi.mocked(graphqlClient.query).mock.calls[0]![0]).toMatchObject({
      variables: { nodeId: "router-a" },
      context: { branch: "branch-1", date: atDate },
    });
  });
});
