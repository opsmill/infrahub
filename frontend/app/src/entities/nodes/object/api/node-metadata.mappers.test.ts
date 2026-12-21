import { describe, expect, it } from "vitest";

import { OwnerOrigin } from "@/shared/api/graphql/generated/types";

import { generateDeletedMetadataNode, generateMetadataNode } from "../../../../../tests/fake/node";
import type {
  MetadataNodeResponse,
  NodeMetadataResponse,
  OwnershipResponse,
} from "./get-node-metadata-from-api";
import { mapToNodeMetadata, toTargetLineageMetadata } from "./node-metadata.mappers";

const response = (
  ownership: OwnershipResponse | null,
  sources: MetadataNodeResponse[] = []
): NodeMetadataResponse => ({
  created_at: "2026-12-01T10:00:00Z",
  created_by: null,
  updated_at: "2026-12-02T10:00:00Z",
  updated_by: null,
  ownership,
  sources,
});

const DEVICE = generateMetadataNode({
  id: "device-1",
  display_label: "atl1-edge1",
  kind: "InfraDevice",
});
const NETOPS = generateMetadataNode({ id: "group-netops", display_label: "NetOps" });
const SECURITY = generateMetadataNode({ id: "group-security", display_label: "Security" });
const PROFILE = generateMetadataNode({
  id: "profile-1",
  display_label: "edge-profile",
  kind: "ProfileInfraDevice",
});

describe("mapToNodeMetadata", () => {
  it("tells a node that nothing gives owners to", () => {
    // GIVEN
    const nodeMetadata = response({ origin: null, origin_node: null, owners: [] });

    // WHEN
    const metadata = mapToNodeMetadata(nodeMetadata);

    // THEN
    expect(metadata.ownership).toEqual({ status: "not-set" });
  });

  it("tells a node set to no owner on itself", () => {
    // GIVEN
    const nodeMetadata = response({ origin: OwnerOrigin.SELF, origin_node: DEVICE, owners: [] });

    // WHEN
    const metadata = mapToNodeMetadata(nodeMetadata);

    // THEN
    expect(metadata.ownership).toEqual({
      status: "no-owner",
      origin: { from: "self" },
    });
  });

  it("tells a node that inherits no owner from its parent", () => {
    // GIVEN
    const parent = generateMetadataNode({
      id: "site-1",
      display_label: "atl1",
      kind: "LocationSite",
    });
    const nodeMetadata = response({ origin: OwnerOrigin.PARENT, origin_node: parent, owners: [] });

    // WHEN
    const metadata = mapToNodeMetadata(nodeMetadata);

    // THEN
    expect(metadata.ownership).toEqual({
      status: "no-owner",
      origin: {
        from: "parent",
        node: { id: "site-1", display_label: "atl1", hfid: null, __typename: "LocationSite" },
      },
    });
  });

  it("keeps the owners in the order Infrahub returns them", () => {
    // GIVEN
    const nodeMetadata = response({
      origin: OwnerOrigin.SELF,
      origin_node: DEVICE,
      owners: [SECURITY, NETOPS],
    });

    // WHEN
    const metadata = mapToNodeMetadata(nodeMetadata);

    // THEN
    expect(metadata.ownership).toEqual({
      status: "has-owners",
      origin: { from: "self" },
      owners: {
        nodes: [
          {
            id: "group-security",
            display_label: "Security",
            hfid: null,
            __typename: "CoreAccountGroup",
          },
          {
            id: "group-netops",
            display_label: "NetOps",
            hfid: null,
            __typename: "CoreAccountGroup",
          },
        ],
        deletedIds: [],
      },
    });
  });

  it.each([
    { origin: OwnerOrigin.PROFILE, from: "profile", kind: "ProfileInfraDevice" },
    { origin: OwnerOrigin.TEMPLATE, from: "template", kind: "TemplateInfraDevice" },
  ])("gives the $from that the owners come from", ({ origin, from, kind }) => {
    // GIVEN
    const originNode = generateMetadataNode({
      id: "origin-1",
      display_label: "Edge defaults",
      kind,
    });
    const nodeMetadata = response({ origin, origin_node: originNode, owners: [NETOPS] });

    // WHEN
    const metadata = mapToNodeMetadata(nodeMetadata);

    // THEN
    expect(metadata.ownership).toMatchObject({
      status: "has-owners",
      origin: {
        from,
        node: { id: "origin-1", display_label: "Edge defaults", hfid: null, __typename: kind },
      },
    });
  });

  it("keeps the deleted owners apart from the owners that exist", () => {
    // GIVEN
    const nodeMetadata = response({
      origin: OwnerOrigin.SELF,
      origin_node: DEVICE,
      owners: [
        generateDeletedMetadataNode({ id: "group-old" }),
        NETOPS,
        generateDeletedMetadataNode({ id: "group-older" }),
      ],
    });

    // WHEN
    const metadata = mapToNodeMetadata(nodeMetadata);

    // THEN
    expect(metadata.ownership).toMatchObject({
      status: "has-owners",
      owners: { nodes: [{ id: "group-netops" }], deletedIds: ["group-old", "group-older"] },
    });
  });

  it("keeps owners that were all deleted as owners, not as no owner", () => {
    // GIVEN
    const nodeMetadata = response({
      origin: OwnerOrigin.SELF,
      origin_node: DEVICE,
      owners: [generateDeletedMetadataNode({ id: "group-old" })],
    });

    // WHEN
    const metadata = mapToNodeMetadata(nodeMetadata);

    // THEN
    expect(metadata.ownership).toEqual({
      status: "has-owners",
      origin: { from: "self" },
      owners: { nodes: [], deletedIds: ["group-old"] },
    });
  });

  it("gives no origin node when the template that gave the owners was deleted", () => {
    // GIVEN
    const nodeMetadata = response({
      origin: OwnerOrigin.TEMPLATE,
      origin_node: generateDeletedMetadataNode({ id: "template-old" }),
      owners: [NETOPS],
    });

    // WHEN
    const metadata = mapToNodeMetadata(nodeMetadata);

    // THEN
    expect(metadata.ownership).toMatchObject({
      origin: { from: "template", node: null },
    });
  });

  it("maps the OBJECT origin to the object origin, without its node", () => {
    // GIVEN
    const nodeMetadata = response({
      origin: OwnerOrigin.OBJECT,
      origin_node: DEVICE,
      owners: [NETOPS],
    });

    // WHEN
    const metadata = mapToNodeMetadata(nodeMetadata);

    // THEN
    expect(metadata.ownership).toEqual({
      status: "has-owners",
      origin: { from: "object" },
      owners: { nodes: [expect.objectContaining({ id: "group-netops" })], deletedIds: [] },
    });
  });

  it("keeps the sources in the order Infrahub returns them and the deleted ones apart", () => {
    // GIVEN
    const repository = generateMetadataNode({
      id: "repo-1",
      display_label: "infrahub-demo",
      kind: "CoreRepository",
    });
    const admin = generateMetadataNode({
      id: "account-1",
      display_label: "admin",
      kind: "CoreAccount",
    });
    const nodeMetadata = response({ origin: null, origin_node: null, owners: [] }, [
      repository,
      generateDeletedMetadataNode({ id: "pool-old" }),
      admin,
    ]);

    // WHEN
    const metadata = mapToNodeMetadata(nodeMetadata);

    // THEN
    expect(metadata.sources).toMatchObject({
      nodes: [{ id: "repo-1" }, { id: "account-1" }],
      deletedIds: ["pool-old"],
    });
  });

  it("gives no ownership for a node that cannot have owners", () => {
    // GIVEN
    const nodeMetadata = response(null);

    // WHEN
    const metadata = mapToNodeMetadata(nodeMetadata);

    // THEN
    expect(metadata).toEqual({
      created_at: "2026-12-01T10:00:00Z",
      created_by: null,
      updated_at: "2026-12-02T10:00:00Z",
      updated_by: null,
      ownership: null,
      sources: { nodes: [], deletedIds: [] },
    });
  });
});

describe("toTargetLineageMetadata", () => {
  it("joins the owners and the sources that a profile gives to each field", () => {
    // GIVEN
    const nodeMetadata = {
      target_ownership: { origin: OwnerOrigin.SELF, origin_node: PROFILE, owners: [NETOPS] },
      target_sources: [SECURITY],
      target_field_ownership: [
        { field: "description", ownership: { origin: null, origin_node: null, owners: [] } },
        {
          field: "status",
          ownership: { origin: OwnerOrigin.SELF, origin_node: PROFILE, owners: [] },
        },
      ],
      target_field_sources: [
        { field: "description", sources: [SECURITY] },
        { field: "status", sources: [] },
      ],
    };

    // WHEN
    const lineage = toTargetLineageMetadata(nodeMetadata);

    // THEN
    expect(lineage).toEqual({
      object: {
        ownership: {
          status: "has-owners",
          origin: { from: "self" },
          owners: {
            nodes: [
              {
                id: "group-netops",
                display_label: "NetOps",
                hfid: null,
                __typename: "CoreAccountGroup",
              },
            ],
            deletedIds: [],
          },
        },
        sources: {
          nodes: [
            {
              id: "group-security",
              display_label: "Security",
              hfid: null,
              __typename: "CoreAccountGroup",
            },
          ],
          deletedIds: [],
        },
      },
      fields: {
        description: {
          ownership: { status: "not-set" },
          sources: {
            nodes: [
              {
                id: "group-security",
                display_label: "Security",
                hfid: null,
                __typename: "CoreAccountGroup",
              },
            ],
            deletedIds: [],
          },
        },
        status: {
          ownership: { status: "no-owner", origin: { from: "self" } },
          sources: { nodes: [], deletedIds: [] },
        },
      },
    });
  });
});
