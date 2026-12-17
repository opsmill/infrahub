import { type DocumentNode, print } from "graphql";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import { getGeneratorDefinitionsForNodeFromApi } from "./get-generator-definitions-for-node-from-api";

vi.mock("@/shared/api/graphql/client", async (importOriginal) => ({
  ...(await importOriginal()),
  graphqlClient: { query: vi.fn() },
}));

const sentQuery = () =>
  print(vi.mocked(graphqlClient.query).mock.calls[0]![0].query as DocumentNode);

describe("getGeneratorDefinitionsForNodeFromApi", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(graphqlClient.query).mockResolvedValue({
      data: { CoreGeneratorDefinition: { edges: [] } },
    } as any);
  });

  it("reads the generator definitions with the generator document", async () => {
    // WHEN
    await getGeneratorDefinitionsForNodeFromApi({
      nodeId: "router-a",
      branchName: "branch-1",
      atDate: null,
    });

    // THEN
    expect(sentQuery()).toContain("query GetGeneratorDefinitionsForNode($nodeId: ID!)");
    expect(sentQuery()).toContain("CoreGeneratorDefinition {");
  });
});
