import { beforeEach, describe, expect, it, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import { runCheckDefinitionFromApi } from "./run-check-definition-from-api";

// The identity stub for the gql.tada tag keeps the mutation a plain string the assertions can read.
vi.mock("@/shared/api/graphql/client", () => ({
  graphql: (query: string) => query,
  graphqlClient: { mutate: vi.fn() },
}));

const lastCall = () => vi.mocked(graphqlClient.mutate).mock.calls[0]![0];
const sentMutation = () => lastCall().mutation as unknown as string;
const sentVariables = () => lastCall().variables as Record<string, unknown>;

describe("runCheckDefinitionFromApi", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(graphqlClient.mutate).mockResolvedValue({ data: {} } as any);
  });

  it("starts the run without waiting for it to finish", async () => {
    // WHEN
    await runCheckDefinitionFromApi({ branchName: "branch-1", checkDefinitionId: "check-1" });

    // THEN
    expect(sentMutation()).toContain("wait_until_completion: false");
    expect(sentMutation()).toContain("data: { id: $id, nodes: $nodes }");
    expect(lastCall().context).toMatchObject({ branch: "branch-1" });
  });

  it("omits the nodes when no node is given", async () => {
    // WHEN
    await runCheckDefinitionFromApi({ branchName: "branch-1", checkDefinitionId: "check-1" });

    // THEN
    expect(sentVariables()).toEqual({ id: "check-1" });
  });

  it("omits the nodes when the list of nodes is empty", async () => {
    // WHEN
    await runCheckDefinitionFromApi({
      branchName: "branch-1",
      checkDefinitionId: "check-1",
      targetNodeIds: [],
    });

    // THEN
    expect(sentVariables()).toEqual({ id: "check-1" });
  });

  it("sends the chosen nodes", async () => {
    // WHEN
    await runCheckDefinitionFromApi({
      branchName: "branch-1",
      checkDefinitionId: "check-1",
      targetNodeIds: ["node-a", "node-b"],
    });

    // THEN
    expect(sentVariables()).toEqual({ id: "check-1", nodes: ["node-a", "node-b"] });
  });
});
