import { beforeEach, describe, expect, it, vi } from "vitest";

import { OwnerOrigin } from "@/shared/api/graphql/generated/types";

import { getObjectForEditingFromApi } from "@/entities/nodes/object/api/get-object-for-editing-from-api";
import type { NodeSchema, ProfileSchema } from "@/entities/schema/domain/model/schema";

import {
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
} from "../../../../../../tests/fake/schema";
import { getObjectForEditing } from "./get-object-for-editing";

vi.mock("@/entities/nodes/object/api/get-object-for-editing-from-api");

const NETOPS = {
  id: "group-netops",
  kind: "CoreAccountGroup",
  display_label: "NetOps",
  hfid: null,
  is_deleted: false,
};

const NODE_METADATA = {
  permissions: {
    hand_over: "DENY",
    update: "ALLOW",
    delete: "ALLOW",
    fields: [{ field: "profiles", update: "DENY" }],
  },
  ownership: { origin: OwnerOrigin.SELF, origin_node: null, owners: [] },
  sources: [],
  target_ownership: { origin: OwnerOrigin.SELF, origin_node: null, owners: [NETOPS] },
  target_sources: [NETOPS],
  target_field_ownership: [
    {
      field: "description",
      ownership: { origin: OwnerOrigin.SELF, origin_node: null, owners: [NETOPS] },
    },
  ],
  target_field_sources: [],
};

const NETOPS_NODES = {
  nodes: [
    { id: "group-netops", display_label: "NetOps", hfid: null, __typename: "CoreAccountGroup" },
  ],
  deletedIds: [],
};

function mockObjectResponse({
  kind,
  nodeMetadata,
}: {
  kind: string;
  nodeMetadata:
    | (Omit<typeof NODE_METADATA, "permissions"> & {
        permissions: typeof NODE_METADATA.permissions | null;
      })
    | null;
}) {
  vi.mocked(getObjectForEditingFromApi).mockResolvedValue({
    data: {
      [kind]: {
        edges: [
          {
            node: { id: "object-1", display_label: "Object 1", __typename: kind },
            node_metadata: nodeMetadata,
          },
        ],
      },
    },
  } as Awaited<ReturnType<typeof getObjectForEditingFromApi>>);
}

function getObject(schema: NodeSchema | ProfileSchema) {
  return getObjectForEditing({
    schema,
    objectKind: schema.kind as string,
    objectId: "object-1",
    branchName: "main",
    atDate: null,
  });
}

describe("getObjectForEditing", () => {
  beforeEach(() => {
    vi.mocked(getObjectForEditingFromApi).mockReset();
  });

  it("honors separate hand-over and profiles denials when the object allows updates", async () => {
    const schema = generateNodeSchema({
      kind: "InfraDevice",
      relationships: [generateRelationshipSchema({ name: "profiles" })],
    });
    mockObjectResponse({ kind: "InfraDevice", nodeMetadata: NODE_METADATA });
    const result = await getObject(schema);
    expect(result.metadataPermissions?.owners.isAllowed).toBe(false);
    expect(result.metadataPermissions?.sources.isAllowed).toBe(true);
    expect(result.profilesDecision?.isAllowed).toBe(false);
  });

  it("leaves metadata permissions unspecified when the report is absent", async () => {
    const schema = generateNodeSchema({ kind: "InfraDevice" });
    mockObjectResponse({
      kind: "InfraDevice",
      nodeMetadata: { ...NODE_METADATA, permissions: null },
    });
    expect((await getObject(schema)).metadataPermissions).toBeUndefined();
  });

  it("allows owner changes with a hand-over grant", async () => {
    const schema = generateNodeSchema({ kind: "InfraDevice" });
    mockObjectResponse({
      kind: "InfraDevice",
      nodeMetadata: {
        ...NODE_METADATA,
        permissions: { ...NODE_METADATA.permissions, hand_over: "ALLOW" },
      },
    });
    expect((await getObject(schema)).metadataPermissions?.owners.isAllowed).toBe(true);
  });

  it.each([
    ["profile", generateProfileSchema({ kind: "ProfileInfraDevice" })],
    ["template", generateNodeSchema({ namespace: "Template", kind: "TemplateInfraDevice" })],
  ])("returns what a %s gives to its objects and to their fields", async (_, schema) => {
    // GIVEN
    mockObjectResponse({ kind: schema.kind as string, nodeMetadata: NODE_METADATA });

    // WHEN
    const { targetLineageMetadata } = await getObject(schema);

    // THEN
    expect(targetLineageMetadata).toEqual({
      object: {
        ownership: { status: "has-owners", origin: { from: "self" }, owners: NETOPS_NODES },
        sources: NETOPS_NODES,
      },
      fields: {
        description: {
          ownership: { status: "has-owners", origin: { from: "self" }, owners: NETOPS_NODES },
          sources: { nodes: [], deletedIds: [] },
        },
      },
    });
  });

  it("returns nothing given to objects for an object that is not a profile or a template", async () => {
    // GIVEN
    const schema = generateNodeSchema({ kind: "InfraDevice" });
    mockObjectResponse({ kind: "InfraDevice", nodeMetadata: NODE_METADATA });

    // WHEN
    const { targetLineageMetadata } = await getObject(schema);

    // THEN
    expect(targetLineageMetadata).toBeNull();
  });

  it("returns nothing given to objects when the profile has no node metadata", async () => {
    // GIVEN
    const schema = generateProfileSchema({ kind: "ProfileInfraDevice" });
    mockObjectResponse({ kind: "ProfileInfraDevice", nodeMetadata: null });

    // WHEN
    const { targetLineageMetadata } = await getObject(schema);

    // THEN
    expect(targetLineageMetadata).toBeNull();
  });
});
