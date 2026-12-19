import { beforeEach, describe, expect, it, vi } from "vitest";

import { OwnerOrigin } from "@/shared/api/graphql/generated/types";

import { getRelationshipLineageFromApi } from "@/entities/nodes/object/api/get-relationship-lineage-from-api";

import { getRelationshipLineage } from "./get-relationship-lineage";

vi.mock("@/entities/nodes/object/api/get-relationship-lineage-from-api");

const PARAMS = {
  objectKind: "InfraDevice",
  objectId: "device-1",
  relationshipName: "interfaces",
  branchName: "main",
  atDate: null,
};

const PROFILE = {
  id: "profile-1",
  kind: "ProfileInfraDevice",
  display_label: "Edge devices",
  hfid: null,
  is_deleted: false,
};
const NETOPS = {
  id: "group-netops",
  kind: "CoreAccountGroup",
  display_label: "NetOps",
  hfid: null,
  is_deleted: false,
};
const DELETED = { id: "deleted-1", kind: null, display_label: null, hfid: null, is_deleted: true };

describe("getRelationshipLineage", () => {
  beforeEach(() => {
    vi.mocked(getRelationshipLineageFromApi).mockReset();
  });

  it("returns the owners of the relationship, where they come from, and its sources", async () => {
    // GIVEN
    vi.mocked(getRelationshipLineageFromApi).mockResolvedValue({
      data: {
        InfraDevice: {
          edges: [
            {
              node: {
                interfaces: {
                  ownership: {
                    origin: OwnerOrigin.PROFILE,
                    origin_node: PROFILE,
                    owners: [NETOPS],
                  },
                  sources: [NETOPS, DELETED],
                },
              },
            },
          ],
        },
      },
    });

    // WHEN
    const lineage = await getRelationshipLineage(PARAMS);

    // THEN
    const netops = {
      id: "group-netops",
      display_label: "NetOps",
      hfid: null,
      __typename: "CoreAccountGroup",
    };
    expect(lineage).toEqual({
      ownership: {
        status: "has-owners",
        origin: {
          from: "profile",
          node: {
            id: "profile-1",
            display_label: "Edge devices",
            hfid: null,
            __typename: "ProfileInfraDevice",
          },
        },
        owners: { nodes: [netops], deletedIds: [] },
      },
      sources: { nodes: [netops], deletedIds: ["deleted-1"] },
    });
  });

  it("fails when the node is not found", async () => {
    // GIVEN
    vi.mocked(getRelationshipLineageFromApi).mockResolvedValue({ data: {} });

    // WHEN
    const lineage = getRelationshipLineage(PARAMS);

    // THEN
    await expect(lineage).rejects.toThrow("Cannot find InfraDevice with id device-1");
  });
});
