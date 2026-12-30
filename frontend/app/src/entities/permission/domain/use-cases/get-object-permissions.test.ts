import { describe, expect, it, vi } from "vitest";

import { getPermissionsFromApi } from "../../api/get-permissions-from-api";
import { getObjectPermissions } from "./get-object-permissions";

vi.mock("../../api/get-permissions-from-api");

const kindEdges = [
  {
    node: {
      kind: "InfraDevice",
      view: "ALLOW",
      create: "ALLOW",
      update: "ALLOW",
      delete: "ALLOW",
    },
  },
] as const;

function mockResponse(edges?: unknown) {
  vi.mocked(getPermissionsFromApi).mockResolvedValue({
    data: { InfraDevice: { permissions: { edges: kindEdges }, edges } },
  } as unknown as Awaited<ReturnType<typeof getPermissionsFromApi>>);
}

describe("getObjectPermissions", () => {
  it("adds the decisions Infrahub returns for the node", async () => {
    // GIVEN
    mockResponse([
      {
        node_metadata: {
          permissions: { update: "DENY", delete: "ALLOW", hand_over: "ALLOW", fields: [] },
        },
      },
    ]);

    // WHEN
    const permission = await getObjectPermissions({
      kind: "InfraDevice",
      objectId: "device-1",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(getPermissionsFromApi).toHaveBeenCalledWith(
      expect.objectContaining({ kind: "InfraDevice", objectId: "device-1" })
    );
    expect(permission.update).toEqual({ isAllowed: true });
    expect(permission.node?.handOver).toEqual({ isAllowed: true });
    expect(permission.node?.update).toEqual({
      isAllowed: false,
      message: "You don't have permission to update this object.",
    });
  });

  it("keeps only the kind decisions when the node is not returned", async () => {
    // GIVEN
    mockResponse([]);

    // WHEN
    const permission = await getObjectPermissions({
      kind: "InfraDevice",
      objectId: "device-1",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(permission).not.toHaveProperty("node");
    expect(permission.delete).toEqual({ isAllowed: true });
  });

  it("keeps only the kind decisions when Infrahub returns no permissions for the node", async () => {
    // GIVEN
    mockResponse([{ node_metadata: { permissions: null } }]);

    // WHEN
    const permission = await getObjectPermissions({
      kind: "InfraDevice",
      objectId: "device-1",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(permission).not.toHaveProperty("node");
  });
});
