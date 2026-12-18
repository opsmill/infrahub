import { describe, expect, it } from "vitest";

import { OwnerOrigin } from "@/shared/api/graphql/generated/types";

import type { MetadataNodeResponse } from "./get-node-metadata-from-api";
import type {
  NodeAttributeWithMetadataResponse,
  NodeObjectWithMetadataResponse,
} from "./get-object-from-api";
import { mapToNodeObjectWithMetadata } from "./node.mappers";

const metadataNode = (id: string, displayLabel: string, kind: string): MetadataNodeResponse => ({
  id,
  kind,
  display_label: displayLabel,
  hfid: null,
  is_deleted: false,
});

const NETOPS = metadataNode("group-netops", "NetOps", "CoreAccountGroup");
const SECURITY = metadataNode("group-security", "Security", "CoreAccountGroup");
const REPOSITORY = metadataNode("repo-1", "infrahub-demo", "CoreRepository");
const PROFILE = metadataNode("profile-1", "Edge defaults", "ProfileInfraDevice");
const DEVICE = metadataNode("device-1", "atl1-edge1", "InfraDevice");

const attribute = (
  overrides: Partial<NodeAttributeWithMetadataResponse> = {}
): NodeAttributeWithMetadataResponse => ({
  value: "Edge router",
  updated_at: "2026-12-02T10:00:00Z",
  updated_by: { id: "account-1", display_label: "admin", __typename: "CoreAccount" },
  is_default: false,
  is_from_profile: false,
  is_protected: false,
  is_visible: true,
  source: null,
  owner: null,
  ownership: { origin: null, origin_node: null, owners: [] },
  sources: [],
  ...overrides,
});

const device = (
  description: NodeAttributeWithMetadataResponse
): NodeObjectWithMetadataResponse => ({
  id: "device-1",
  display_label: "atl1-edge1",
  hfid: ["atl1-edge1"],
  __typename: "InfraDevice",
  description,
  site: {
    node: { id: "site-1", display_label: "atl1", __typename: "LocationSite" },
    properties: {
      is_protected: false,
      updated_at: null,
      source: null,
      owner: null,
    },
  },
});

describe("mapToNodeObjectWithMetadata", () => {
  it("maps the owners of an attribute with their origin, and its sources, in the order Infrahub returns them", () => {
    // GIVEN
    const response = device(
      attribute({
        ownership: {
          origin: OwnerOrigin.PROFILE,
          origin_node: PROFILE,
          owners: [SECURITY, NETOPS],
        },
        sources: [REPOSITORY, PROFILE],
      })
    );

    // WHEN
    const node = mapToNodeObjectWithMetadata(response);

    // THEN
    expect(node.description).toMatchObject({
      value: "Edge router",
      updated_by: { id: "account-1" },
      ownership: {
        status: "owners",
        origin: { from: "profile", node: { id: "profile-1", __typename: "ProfileInfraDevice" } },
        owners: { nodes: [{ id: "group-security" }, { id: "group-netops" }], deletedCount: 0 },
      },
      sources: { nodes: [{ id: "repo-1" }, { id: "profile-1" }], deletedCount: 0 },
    });
  });

  it("maps an attribute set to no owner on itself to no owner, set on itself", () => {
    // GIVEN
    const response = device(
      attribute({ ownership: { origin: OwnerOrigin.SELF, origin_node: DEVICE, owners: [] } })
    );

    // WHEN
    const node = mapToNodeObjectWithMetadata(response);

    // THEN
    expect(node.description).toMatchObject({
      ownership: { status: "no-owner", origin: { from: "self" } },
    });
  });

  it("maps owners that an attribute takes from its node to the object origin", () => {
    // GIVEN
    const response = device(
      attribute({
        ownership: { origin: OwnerOrigin.OBJECT, origin_node: DEVICE, owners: [NETOPS] },
      })
    );

    // WHEN
    const node = mapToNodeObjectWithMetadata(response);

    // THEN
    expect(node.description).toMatchObject({
      ownership: { status: "owners", origin: { from: "object" } },
    });
  });

  it("keeps a null ownership as null", () => {
    // GIVEN
    const response = device(attribute({ ownership: null }));

    // WHEN
    const node = mapToNodeObjectWithMetadata(response);

    // THEN
    expect(node.description).toMatchObject({ ownership: null });
  });

  it("leaves the core fields and the relationships of the node unchanged", () => {
    // GIVEN
    const response = device(attribute());

    // WHEN
    const node = mapToNodeObjectWithMetadata(response);

    // THEN
    expect(node).toMatchObject({
      id: "device-1",
      display_label: "atl1-edge1",
      hfid: ["atl1-edge1"],
      __typename: "InfraDevice",
    });
    expect(node.site).toEqual(response.site);
  });
});
