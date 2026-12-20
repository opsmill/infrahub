import { beforeEach, describe, expect, it, vi } from "vitest";

import { graphqlClient } from "@/shared/api/graphql/client";

import type { NodeSchema } from "@/entities/schema/domain/model/schema";

import {
  generateGenericSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateRelationshipSchema,
} from "../../../../../tests/fake/schema";
import { getObjectForEditingFromApi } from "./get-object-for-editing-from-api";

// `client` also re-exports gql.tada's `graphql` tag, which the module under test uses to build
// the query. Stub it with the identity so the assertions can read the generated query string.
vi.mock("@/shared/api/graphql/client", () => ({
  graphql: (query: string) => query,
  graphqlClient: { query: vi.fn() },
}));

const profilesRelationship = generateRelationshipSchema({
  name: "profiles",
  peer: "CoreProfile",
  identifier: "node__profile",
});

const getGeneratedQuery = () =>
  vi.mocked(graphqlClient.query).mock.calls[0]![0].query as unknown as string;

const getSentVariables = () =>
  vi.mocked(graphqlClient.query).mock.calls[0]![0].variables as Record<string, unknown>;

describe("getObjectForEditingFromApi", () => {
  beforeEach(() => {
    vi.mocked(graphqlClient.query).mockClear();
    vi.mocked(graphqlClient.query).mockResolvedValue({ data: {} } as any);
  });

  it("requests the permissions of each field from the node metadata", async () => {
    // GIVEN
    const schema = generateNodeSchema();

    // WHEN
    await getObjectForEditingFromApi({
      schema,
      objectId: "object-id",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(getGeneratedQuery()).toMatch(
      /node_metadata\s*{\s*permissions\s*{\s*fields\s*{\s*field\s+update\s*}/
    );
    expect(getGeneratedQuery()).not.toContain("update_value");
  });

  it("requests the owners and sources of the object from the node metadata", async () => {
    // GIVEN
    const schema = generateNodeSchema();

    // WHEN
    await getObjectForEditingFromApi({
      schema,
      objectId: "object-id",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(getGeneratedQuery()).toMatch(
      /node_metadata\s*{\s*permissions\s*{[^}]*}\s*}\s*ownership\s*{\s*origin\s+origin_node\s*{[^}]*}\s*owners\s*{[^}]*}\s*}\s*sources\s*{/
    );
  });

  it("requests what a profile gives to its objects and to their fields", async () => {
    // GIVEN
    const schema = generateProfileSchema();

    // WHEN
    await getObjectForEditingFromApi({
      schema,
      objectId: "profile-id",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(getGeneratedQuery()).toMatch(
      /node_metadata\s*{[\s\S]*target_ownership\s*{\s*origin\s+origin_node\s*{[^}]*}\s*owners\s*{[^}]*}\s*}\s*target_sources\s*{[^}]*}\s*target_field_ownership\s*{\s*field\s+ownership\s*{[\s\S]*}\s*target_field_sources\s*{\s*field\s+sources\s*{/
    );
  });

  it("requests nothing an object gives, since only profiles and templates give metadata", async () => {
    // GIVEN
    const schema = generateNodeSchema();

    // WHEN
    await getObjectForEditingFromApi({
      schema,
      objectId: "object-id",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(getGeneratedQuery()).not.toContain("target_");
  });

  it("requests the profiles field for a node exposing a profiles relationship", async () => {
    // GIVEN
    const schema = generateNodeSchema({
      generate_profile: true,
      relationships: [profilesRelationship],
    });

    // WHEN
    await getObjectForEditingFromApi({
      schema,
      objectId: "object-id",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(getGeneratedQuery()).toContain("profiles");
    expect(getGeneratedQuery()).toContain("profile_priority");
  });

  it("does not request the profiles field for a generic without a profiles relationship", async () => {
    // GIVEN
    const schema = generateGenericSchema({
      generate_profile: true,
      relationships: [],
    }) as unknown as NodeSchema;

    // WHEN
    await getObjectForEditingFromApi({
      schema,
      objectId: "object-id",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(getGeneratedQuery()).not.toContain("profiles");
  });

  it("requests the profiles field for a generic exposing a profiles relationship", async () => {
    // GIVEN
    const schema = generateGenericSchema({
      generate_profile: true,
      relationships: [
        generateRelationshipSchema({
          name: "used_by",
          peer: "CoreNode",
          identifier: "profile__node",
        }),
        profilesRelationship,
      ],
    }) as unknown as NodeSchema;

    // WHEN
    await getObjectForEditingFromApi({
      schema,
      objectId: "object-id",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(getGeneratedQuery()).toContain("profiles");
    expect(getGeneratedQuery()).toContain("profile_priority");
  });

  it("declares the object id as a variable instead of inlining it", async () => {
    // GIVEN
    const schema = generateNodeSchema({ relationships: [] });

    // WHEN
    await getObjectForEditingFromApi({
      schema,
      objectId: "object-id",
      branchName: "main",
      atDate: null,
    });

    // THEN
    expect(getGeneratedQuery()).toContain("$ids: [ID]");
    expect(getGeneratedQuery()).toContain("ids: $ids");
    expect(getGeneratedQuery()).not.toContain('ids: ["object-id"]');
    expect(getSentVariables()).toEqual({ ids: ["object-id"] });
  });
});
