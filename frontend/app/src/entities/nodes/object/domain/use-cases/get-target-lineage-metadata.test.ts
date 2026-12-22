import { beforeEach, describe, expect, it, vi } from "vitest";

import { OwnerOrigin } from "@/shared/api/graphql/generated/types";

import { getTargetLineageMetadataFromApi } from "@/entities/nodes/object/api/get-target-lineage-metadata-from-api";

import {
  generateDeletedMetadataNode,
  generateMetadataNode,
} from "../../../../../../tests/fake/node";
import { getTargetLineageMetadata } from "./get-target-lineage-metadata";

vi.mock("@/entities/nodes/object/api/get-target-lineage-metadata-from-api");

const PARAMS = {
  objectKind: "ProfileInfraDevice",
  objectId: "profile-1",
  branchName: "main",
  atDate: null,
};

const PROFILE = generateMetadataNode({
  id: "profile-1",
  kind: "ProfileInfraDevice",
  display_label: "Edge devices",
});
const NETOPS = generateMetadataNode();
const REPOSITORY = generateMetadataNode({
  id: "repository-1",
  kind: "CoreRepository",
  display_label: "edge-configuration",
});
const DELETED = generateDeletedMetadataNode();

const netops = {
  id: "group-netops",
  display_label: "NetOps",
  hfid: null,
  __typename: "CoreAccountGroup",
};
const repository = {
  id: "repository-1",
  display_label: "edge-configuration",
  hfid: null,
  __typename: "CoreRepository",
};
const noNodes = { nodes: [], deletedIds: [] };

describe("getTargetLineageMetadata", () => {
  beforeEach(() => {
    vi.mocked(getTargetLineageMetadataFromApi).mockReset();
  });

  it("returns what the profile gives to its nodes and to each of their fields", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadataFromApi).mockResolvedValue({
      data: {
        ProfileInfraDevice: {
          edges: [
            {
              node_metadata: {
                target_ownership: {
                  origin: OwnerOrigin.SELF,
                  origin_node: PROFILE,
                  owners: [NETOPS, DELETED],
                },
                target_sources: [REPOSITORY],
                target_field_ownership: [
                  {
                    field: "description",
                    ownership: { origin: OwnerOrigin.SELF, origin_node: PROFILE, owners: [] },
                  },
                  {
                    field: "role",
                    ownership: { origin: null, origin_node: null, owners: [] },
                  },
                ],
                target_field_sources: [
                  { field: "description", sources: [] },
                  { field: "role", sources: [REPOSITORY, DELETED] },
                ],
              },
            },
          ],
        },
      },
    });

    // WHEN
    const targetLineageMetadata = await getTargetLineageMetadata(PARAMS);

    // THEN
    expect(targetLineageMetadata).toEqual({
      object: {
        ownership: {
          status: "has-owners",
          origin: { from: "self" },
          owners: { nodes: [netops], deletedIds: ["deleted-node"] },
        },
        sources: { nodes: [repository], deletedIds: [] },
      },
      fields: {
        description: {
          ownership: { status: "no-owner", origin: { from: "self" } },
          sources: noNodes,
        },
        role: {
          ownership: { status: "not-set" },
          sources: { nodes: [repository], deletedIds: ["deleted-node"] },
        },
      },
    });
  });

  it("returns no owners and no sources when the node has no metadata", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadataFromApi).mockResolvedValue({
      data: { ProfileInfraDevice: { edges: [{ node_metadata: null }] } },
    });

    // WHEN
    const targetLineageMetadata = await getTargetLineageMetadata(PARAMS);

    // THEN
    expect(targetLineageMetadata).toEqual({
      object: { ownership: null, sources: noNodes },
      fields: {},
    });
  });

  it("fails with the message of the API when the request has errors", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadataFromApi).mockResolvedValue({
      data: {},
      errors: [{ message: "Permission denied" }],
    } as unknown as Awaited<ReturnType<typeof getTargetLineageMetadataFromApi>>);

    // WHEN
    const targetLineageMetadata = getTargetLineageMetadata(PARAMS);

    // THEN
    await expect(targetLineageMetadata).rejects.toThrow("Permission denied");
  });

  it("fails when the node is not found", async () => {
    // GIVEN
    vi.mocked(getTargetLineageMetadataFromApi).mockResolvedValue({ data: {} });

    // WHEN
    const targetLineageMetadata = getTargetLineageMetadata(PARAMS);

    // THEN
    await expect(targetLineageMetadata).rejects.toThrow(
      "Cannot find ProfileInfraDevice with id profile-1"
    );
  });
});
