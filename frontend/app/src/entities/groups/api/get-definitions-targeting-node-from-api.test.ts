import { type DocumentNode, print } from "graphql";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import { CHECK_DEFINITION_KIND } from "@/entities/checks/domain/model/check-definition";
import { GENERATOR_DEFINITION_KIND } from "@/entities/generators/domain/model/generator";

import { getDefinitionsTargetingNodeFromApi } from "./get-definitions-targeting-node-from-api";

vi.mock("@/shared/api/graphql/client", async (importOriginal) => ({
  ...(await importOriginal()),
  graphqlClient: { query: vi.fn() },
}));

const sentQuery = () =>
  print(vi.mocked(graphqlClient.query).mock.calls[0]![0].query as DocumentNode);

describe("getDefinitionsTargetingNodeFromApi", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(graphqlClient.query).mockResolvedValue({
      data: { CoreCheckDefinition: { edges: [] }, CoreGeneratorDefinition: { edges: [] } },
    } as any);
  });

  it("reads the check definitions with their target group membership of the node", async () => {
    // WHEN
    await getDefinitionsTargetingNodeFromApi({
      definitionKind: CHECK_DEFINITION_KIND,
      nodeId: "router-a",
      branchName: "branch-1",
      atDate: null,
    });

    // THEN
    expect(sentQuery()).toContain("query GetCheckDefinitionsTargetingNode($nodeId: ID!)");
    expect(sentQuery()).toContain("CoreCheckDefinition {");
    expect(sentQuery()).toContain("members(ids: [$nodeId])");
    expect(vi.mocked(graphqlClient.query).mock.calls[0]![0].variables).toEqual({
      nodeId: "router-a",
    });
  });

  it("reads the generator definitions with the generator document", async () => {
    // WHEN
    await getDefinitionsTargetingNodeFromApi({
      definitionKind: GENERATOR_DEFINITION_KIND,
      nodeId: "router-a",
      branchName: "branch-1",
      atDate: null,
    });

    // THEN
    expect(sentQuery()).toContain("query GetGeneratorDefinitionsForNode($nodeId: ID!)");
    expect(sentQuery()).toContain("CoreGeneratorDefinition {");
  });
});
