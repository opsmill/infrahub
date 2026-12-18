import { describe, expect, it } from "vitest";

import { OwnerOrigin } from "@/shared/api/graphql/generated/types";

import type {
  MetadataNodeResponse,
  NodeMetadataResponse,
  OwnershipResponse,
} from "./get-node-metadata-from-api";
import { mapToNodeMetadataWithOwners } from "./node-metadata.mappers";

const metadataNode = (
  id: string,
  displayLabel: string,
  kind = "CoreAccountGroup"
): MetadataNodeResponse => ({
  id,
  kind,
  display_label: displayLabel,
  hfid: null,
  is_deleted: false,
});

const deletedNode = (id: string): MetadataNodeResponse => ({
  id,
  kind: null,
  display_label: null,
  hfid: null,
  is_deleted: true,
});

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

const DEVICE = metadataNode("device-1", "atl1-edge1", "InfraDevice");
const NETOPS = metadataNode("group-netops", "NetOps");
const SECURITY = metadataNode("group-security", "Security");

describe("mapToNodeMetadataWithOwners", () => {
  it("tells a node that nothing gives owners to", () => {
    // WHEN
    const metadata = mapToNodeMetadataWithOwners(
      response({ origin: null, origin_node: null, owners: [] })
    );

    // THEN
    expect(metadata.ownership).toEqual({ status: "not-set" });
  });

  it("tells a node set to no owner on itself", () => {
    // WHEN
    const metadata = mapToNodeMetadataWithOwners(
      response({ origin: OwnerOrigin.SELF, origin_node: DEVICE, owners: [] })
    );

    // THEN
    expect(metadata.ownership).toEqual({
      status: "no-owner",
      origin: { from: "self" },
    });
  });

  it("tells a node that inherits no owner from its parent", () => {
    // GIVEN
    const parent = metadataNode("site-1", "atl1", "LocationSite");

    // WHEN
    const metadata = mapToNodeMetadataWithOwners(
      response({ origin: OwnerOrigin.PARENT, origin_node: parent, owners: [] })
    );

    // THEN
    expect(metadata.ownership).toEqual({
      status: "no-owner",
      origin: {
        from: "parent",
        node: { id: "site-1", display_label: "atl1", hfid: null, __typename: "LocationSite" },
      },
    });
  });

  it("gives the owners set on the node in alphabetical order", () => {
    // WHEN
    const metadata = mapToNodeMetadataWithOwners(
      response({ origin: OwnerOrigin.SELF, origin_node: DEVICE, owners: [SECURITY, NETOPS] })
    );

    // THEN
    expect(metadata.ownership).toEqual({
      status: "owners",
      origin: { from: "self" },
      owners: {
        nodes: [
          {
            id: "group-netops",
            display_label: "NetOps",
            hfid: null,
            __typename: "CoreAccountGroup",
          },
          {
            id: "group-security",
            display_label: "Security",
            hfid: null,
            __typename: "CoreAccountGroup",
          },
        ],
        deletedCount: 0,
      },
    });
  });

  it.each([
    { origin: OwnerOrigin.PROFILE, from: "profile", kind: "ProfileInfraDevice" },
    { origin: OwnerOrigin.TEMPLATE, from: "template", kind: "TemplateInfraDevice" },
  ])("gives the $from that the owners come from", ({ origin, from, kind }) => {
    // GIVEN
    const originNode = metadataNode("origin-1", "Edge defaults", kind);

    // WHEN
    const metadata = mapToNodeMetadataWithOwners(
      response({ origin, origin_node: originNode, owners: [NETOPS] })
    );

    // THEN
    expect(metadata.ownership).toMatchObject({
      status: "owners",
      origin: {
        from,
        node: { id: "origin-1", display_label: "Edge defaults", hfid: null, __typename: kind },
      },
    });
  });

  it("counts the deleted owners apart from the owners that exist", () => {
    // WHEN
    const metadata = mapToNodeMetadataWithOwners(
      response({
        origin: OwnerOrigin.SELF,
        origin_node: DEVICE,
        owners: [deletedNode("group-old"), NETOPS, deletedNode("group-older")],
      })
    );

    // THEN
    expect(metadata.ownership).toMatchObject({
      status: "owners",
      owners: { nodes: [{ id: "group-netops" }], deletedCount: 2 },
    });
  });

  it("keeps owners that were all deleted as owners, not as no owner", () => {
    // WHEN
    const metadata = mapToNodeMetadataWithOwners(
      response({
        origin: OwnerOrigin.SELF,
        origin_node: DEVICE,
        owners: [deletedNode("group-old")],
      })
    );

    // THEN
    expect(metadata.ownership).toEqual({
      status: "owners",
      origin: { from: "self" },
      owners: { nodes: [], deletedCount: 1 },
    });
  });

  it("gives no origin node when the template that gave the owners was deleted", () => {
    // WHEN
    const metadata = mapToNodeMetadataWithOwners(
      response({
        origin: OwnerOrigin.TEMPLATE,
        origin_node: deletedNode("template-old"),
        owners: [NETOPS],
      })
    );

    // THEN
    expect(metadata.ownership).toMatchObject({
      origin: { from: "template", node: null },
    });
  });

  it("refuses the origin that only a field can have", () => {
    // WHEN
    const map = () =>
      mapToNodeMetadataWithOwners(
        response({ origin: OwnerOrigin.OBJECT, origin_node: DEVICE, owners: [NETOPS] })
      );

    // THEN
    expect(map).toThrow("OBJECT");
  });

  it("gives the sources in alphabetical order and counts the deleted ones", () => {
    // GIVEN
    const repository = metadataNode("repo-1", "infrahub-demo", "CoreRepository");
    const admin = metadataNode("account-1", "admin", "CoreAccount");

    // WHEN
    const metadata = mapToNodeMetadataWithOwners(
      response({ origin: null, origin_node: null, owners: [] }, [
        repository,
        deletedNode("pool-old"),
        admin,
      ])
    );

    // THEN
    expect(metadata.sources).toMatchObject({
      nodes: [{ id: "account-1" }, { id: "repo-1" }],
      deletedCount: 1,
    });
  });

  it("sorts names alphabetically whatever their case", () => {
    // WHEN
    const metadata = mapToNodeMetadataWithOwners(
      response({ origin: null, origin_node: null, owners: [] }, [
        metadataNode("zeta", "Zeta Team"),
        metadataNode("admin", "admin"),
        metadataNode("network", "Network Engineers"),
      ])
    );

    // THEN
    expect(metadata.sources.nodes.map((node) => node.display_label)).toEqual([
      "admin",
      "Network Engineers",
      "Zeta Team",
    ]);
  });

  it("sorts a node without a label by its ID", () => {
    // GIVEN
    const unlabelled = { ...metadataNode("b-id", ""), display_label: null };

    // WHEN
    const metadata = mapToNodeMetadataWithOwners(
      response({ origin: null, origin_node: null, owners: [] }, [
        metadataNode("x", "c-label"),
        unlabelled,
        metadataNode("y", "a-label"),
      ])
    );

    // THEN
    expect(metadata.sources.nodes.map((node) => node.id)).toEqual(["y", "b-id", "x"]);
  });

  it("gives no ownership for a node that cannot have owners", () => {
    // WHEN
    const metadata = mapToNodeMetadataWithOwners(response(null));

    // THEN
    expect(metadata).toEqual({
      created_at: "2026-12-01T10:00:00Z",
      created_by: null,
      updated_at: "2026-12-02T10:00:00Z",
      updated_by: null,
      ownership: null,
      sources: { nodes: [], deletedCount: 0 },
    });
  });
});
