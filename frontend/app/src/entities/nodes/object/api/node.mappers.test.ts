import { describe, expect, it } from "vitest";

import { OwnerOrigin } from "@/shared/api/graphql/generated/types";

import type { MetadataNodeResponse } from "./get-node-metadata-from-api";
import type {
  FieldPermissionResponse,
  NodeAttributeWithMetadataResponse,
  NodeObjectWithMetadataResponse,
  NodeRelationshipManyWithMetadataResponse,
  NodeRelationshipOneWithMetadataResponse,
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
  is_visible: true,
  source: null,
  owner: null,
  ownership: { origin: null, origin_node: null, owners: [] },
  sources: [],
  ...overrides,
});

const linkProperties = {
  updated_at: "2026-12-01T09:00:00Z",
  source: { id: "repo-1", display_label: "infrahub-demo", __typename: "CoreRepository" },
  owner: null,
};

const site = (
  overrides: Partial<NodeRelationshipOneWithMetadataResponse> = {}
): NodeRelationshipOneWithMetadataResponse => ({
  node: { id: "site-1", display_label: "atl1", __typename: "LocationSite" },
  properties: linkProperties,
  ownership: { origin: null, origin_node: null, owners: [] },
  sources: [],
  ...overrides,
});

const tags = (
  overrides: Partial<NodeRelationshipManyWithMetadataResponse> = {}
): NodeRelationshipManyWithMetadataResponse => ({
  edges: [
    {
      node: { id: "tag-1", display_label: "red", __typename: "BuiltinTag" },
      properties: linkProperties,
    },
    {
      node: { id: "tag-2", display_label: "blue", __typename: "BuiltinTag" },
      properties: linkProperties,
    },
  ],
  ownership: { origin: null, origin_node: null, owners: [] },
  sources: [],
  ...overrides,
});

interface DeviceFields {
  description?: NodeAttributeWithMetadataResponse;
  site?: NodeRelationshipOneWithMetadataResponse;
  tags?: NodeRelationshipManyWithMetadataResponse;
}

const device = ({
  description = attribute(),
  site: siteField = site(),
  tags: tagsField = tags(),
}: DeviceFields = {}): NodeObjectWithMetadataResponse => ({
  id: "device-1",
  display_label: "atl1-edge1",
  hfid: ["atl1-edge1"],
  __typename: "InfraDevice",
  description,
  site: siteField,
  tags: tagsField,
});

const fieldPermissions = (fields: Array<FieldPermissionResponse>) => ({ permissions: { fields } });

describe("mapToNodeObjectWithMetadata", () => {
  it("maps the owners of an attribute with their origin, and its sources, in the order Infrahub returns them", () => {
    // GIVEN
    const response = device({
      description: attribute({
        ownership: {
          origin: OwnerOrigin.PROFILE,
          origin_node: PROFILE,
          owners: [SECURITY, NETOPS],
        },
        sources: [REPOSITORY, PROFILE],
      }),
    });

    // WHEN
    const node = mapToNodeObjectWithMetadata({ node: response, nodeMetadata: null });

    // THEN
    expect(node.description).toMatchObject({
      value: "Edge router",
      updated_by: { id: "account-1" },
      ownership: {
        status: "has-owners",
        origin: { from: "profile", node: { id: "profile-1", __typename: "ProfileInfraDevice" } },
        owners: { nodes: [{ id: "group-security" }, { id: "group-netops" }], deletedIds: [] },
      },
      sources: { nodes: [{ id: "repo-1" }, { id: "profile-1" }], deletedIds: [] },
    });
  });

  it("maps an attribute set to no owner on itself to no owner, set on itself", () => {
    // GIVEN
    const response = device({
      description: attribute({
        ownership: { origin: OwnerOrigin.SELF, origin_node: DEVICE, owners: [] },
      }),
    });

    // WHEN
    const node = mapToNodeObjectWithMetadata({ node: response, nodeMetadata: null });

    // THEN
    expect(node.description).toMatchObject({
      ownership: { status: "no-owner", origin: { from: "self" } },
    });
  });

  it("maps owners that an attribute takes from its node to the object origin", () => {
    // GIVEN
    const response = device({
      description: attribute({
        ownership: { origin: OwnerOrigin.OBJECT, origin_node: DEVICE, owners: [NETOPS] },
      }),
    });

    // WHEN
    const node = mapToNodeObjectWithMetadata({ node: response, nodeMetadata: null });

    // THEN
    expect(node.description).toMatchObject({
      ownership: { status: "has-owners", origin: { from: "object" } },
    });
  });

  it("keeps a null ownership as null", () => {
    // GIVEN
    const response = device({ description: attribute({ ownership: null }) });

    // WHEN
    const node = mapToNodeObjectWithMetadata({ node: response, nodeMetadata: null });

    // THEN
    expect(node.description).toMatchObject({ ownership: null });
  });

  it("maps the owners and the sources of a relationship with one peer, and keeps its peer and the metadata of its link", () => {
    // GIVEN
    const response = device({
      site: site({
        ownership: {
          origin: OwnerOrigin.PROFILE,
          origin_node: PROFILE,
          owners: [SECURITY, NETOPS],
        },
        sources: [REPOSITORY],
      }),
    });

    // WHEN
    const node = mapToNodeObjectWithMetadata({ node: response, nodeMetadata: null });

    // THEN
    expect(node.site).toEqual({
      node: { id: "site-1", display_label: "atl1", __typename: "LocationSite" },
      properties: linkProperties,
      ownership: {
        status: "has-owners",
        origin: {
          from: "profile",
          node: {
            id: "profile-1",
            display_label: "Edge defaults",
            hfid: null,
            __typename: "ProfileInfraDevice",
          },
        },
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
      },
      sources: {
        nodes: [
          {
            id: "repo-1",
            display_label: "infrahub-demo",
            hfid: null,
            __typename: "CoreRepository",
          },
        ],
        deletedIds: [],
      },
      permissions: null,
    });
  });

  it("maps the owners of a relationship with one peer that has no peer", () => {
    // GIVEN
    const response = device({
      site: site({
        node: null,
        ownership: { origin: OwnerOrigin.SELF, origin_node: DEVICE, owners: [NETOPS] },
      }),
    });

    // WHEN
    const node = mapToNodeObjectWithMetadata({ node: response, nodeMetadata: null });

    // THEN
    expect(node.site).toMatchObject({
      node: null,
      ownership: { status: "has-owners", origin: { from: "self" } },
    });
  });

  it("maps the owners of a relationship with several peers once for the relationship, and keeps its peers", () => {
    // GIVEN
    const tagsResponse = tags({
      ownership: { origin: OwnerOrigin.OBJECT, origin_node: DEVICE, owners: [NETOPS] },
    });

    // WHEN
    const node = mapToNodeObjectWithMetadata({
      node: device({ tags: tagsResponse }),
      nodeMetadata: null,
    });

    // THEN
    expect(node.tags).toMatchObject({
      edges: tagsResponse.edges,
      ownership: { status: "has-owners", origin: { from: "object" } },
      sources: { nodes: [], deletedIds: [] },
    });
    expect(node.tags).toHaveProperty("edges", tagsResponse.edges);
  });

  it("keeps a null ownership of a relationship without peers as null", () => {
    // GIVEN
    const response = device({ tags: tags({ edges: [], ownership: null }) });

    // WHEN
    const node = mapToNodeObjectWithMetadata({ node: response, nodeMetadata: null });

    // THEN
    expect(node.tags).toEqual({
      edges: [],
      ownership: null,
      sources: { nodes: [], deletedIds: [] },
      permissions: null,
    });
  });

  it("gives each attribute and relationship the edit permission that Infrahub returns for it", () => {
    // GIVEN
    const nodeMetadata = fieldPermissions([
      { field: "description", update: "ALLOW_OTHER" },
      { field: "site", update: "DENY" },
      { field: "tags", update: "ALLOW" },
    ]);

    // WHEN
    const node = mapToNodeObjectWithMetadata({ node: device(), nodeMetadata });

    // THEN
    expect(node.description).toMatchObject({ permissions: { edit: "ALLOW_OTHER" } });
    expect(node.site).toMatchObject({ permissions: { edit: "DENY" } });
    expect(node.tags).toMatchObject({ permissions: { edit: "ALLOW" } });
  });

  it("gives no permissions to a field that Infrahub returns no permission for", () => {
    // GIVEN
    const nodeMetadata = fieldPermissions([{ field: "description", update: "DENY" }]);

    // WHEN
    const node = mapToNodeObjectWithMetadata({ node: device(), nodeMetadata });

    // THEN
    expect(node.site).toMatchObject({ permissions: null });
    expect(node.tags).toMatchObject({ permissions: null });
  });

  it("gives no permissions to any field when the request did not ask for them", () => {
    // GIVEN
    const response = device();

    // WHEN
    const node = mapToNodeObjectWithMetadata({ node: response, nodeMetadata: null });

    // THEN
    expect(node.description).toMatchObject({ permissions: null });
    expect(node.site).toMatchObject({ permissions: null });
    expect(node.tags).toMatchObject({ permissions: null });
  });

  it("gives no permissions to any field when Infrahub returns no permissions", () => {
    // GIVEN
    const nodeMetadata = { permissions: null };

    // WHEN
    const node = mapToNodeObjectWithMetadata({ node: device(), nodeMetadata });

    // THEN
    expect(node.description).toMatchObject({ permissions: null });
  });

  it("leaves the core fields of the node unchanged", () => {
    // GIVEN
    const response = device();

    // WHEN
    const node = mapToNodeObjectWithMetadata({ node: response, nodeMetadata: null });

    // THEN
    expect(node).toMatchObject({
      id: "device-1",
      display_label: "atl1-edge1",
      hfid: ["atl1-edge1"],
      __typename: "InfraDevice",
    });
  });
});
