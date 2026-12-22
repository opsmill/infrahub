import { beforeEach, describe, expect, it, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import { getPermissionsFromApi } from "./get-permissions-from-api";

vi.mock("@/shared/api/graphql/client", () => ({
  graphql: (query: string) => query,
  graphqlClient: { query: vi.fn() },
}));

describe("getPermissionsFromApi", () => {
  const mockQuery = vi.mocked(graphqlClient.query);

  beforeEach(() => {
    mockQuery.mockReset();
    mockQuery.mockResolvedValue({ data: {} });
  });

  it("asks only for the kind decisions when no object is given", async () => {
    // WHEN
    await getPermissionsFromApi({ kind: "InfraDevice", branchName: "main", atDate: null });

    // THEN
    const { query, variables, context } = mockQuery.mock.calls[0]![0];
    expect(String(query)).toMatch(/InfraDevice\s*\{\s*permissions\s*\{/);
    expect(String(query)).not.toMatch(/node_metadata/);
    expect(variables).toBeUndefined();
    expect(context).toEqual({ branch: "main", date: null });
  });

  it("asks for the decisions of the kind and of the node in the same request", async () => {
    // WHEN
    await getPermissionsFromApi({
      kind: "InfraDevice",
      objectId: "device-1",
      branchName: "main",
      atDate: null,
    });

    // THEN
    const { query, variables, context } = mockQuery.mock.calls[0]![0];
    expect(String(query)).toMatch(/query\s+getNodePermissions_InfraDevice\s*\(\$ids:\s*\[ID\]\)/);
    expect(String(query)).toMatch(/InfraDevice\s*\(ids:\s*\$ids\)\s*\{\s*permissions\s*\{/);
    expect(String(query)).toMatch(
      /edges\s*\{\s*node_metadata\s*\{\s*permissions\s*\{\s*hand_over\s+fields\s*\{\s*field\s+update\s*\}\s+update\s+delete/
    );
    expect(variables).toEqual({ ids: ["device-1"] });
    expect(context).toEqual({ branch: "main", date: null });
  });
});
