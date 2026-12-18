import { EnumType, jsonToGraphQLQuery } from "json-to-graphql-query";
import { describe, expect, it } from "vitest";

import {
  addAttributesToRequest,
  addFiltersToRequest,
  addOrderByToRequest,
  addRelationshipsToRequest,
} from "@/shared/api/graphql/utils";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import type { Sort } from "@/entities/nodes/sort/domain/model/sort";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

import { generateAttributeSchema, generateRelationshipSchema } from "../../../../tests/fake/schema";

describe("addAttributesToRequest", () => {
  it("should return base fragment for simple attribute", () => {
    // GIVEN
    const attributes: Array<AttributeSchema> = [
      generateAttributeSchema({ name: "test", kind: "Text" }),
    ];

    // WHEN
    const result = addAttributesToRequest(attributes);

    // THEN
    expect(result).toEqual({
      test: {
        id: true,
        value: true,
      },
    });
  });

  it("should add dropdown specific fields for dropdown attributes", () => {
    // GIVEN
    const attributes: Array<AttributeSchema> = [
      generateAttributeSchema({ name: "test", kind: "Dropdown" }),
    ];

    // WHEN
    const result = addAttributesToRequest(attributes);

    // THEN
    expect(result).toEqual({
      test: {
        id: true,
        value: true,
        color: true,
        description: true,
        label: true,
      },
    });
  });

  it("selects the update account, owners and sources of an attribute, next to the deprecated owner and source, when withMetadata is true", () => {
    // GIVEN
    const attributes: Array<AttributeSchema> = [
      generateAttributeSchema({ name: "test", kind: "Text" }),
    ];

    // WHEN
    const result = addAttributesToRequest(attributes, { withMetadata: true });

    // THEN
    expect(result).toEqual({
      test: {
        id: true,
        value: true,
        updated_at: true,
        is_default: true,
        is_from_profile: true,
        is_protected: true,
        source: {
          id: true,
          hfid: true,
          display_label: true,
          __typename: true,
        },
        owner: {
          id: true,
          hfid: true,
          display_label: true,
          __typename: true,
        },
        updated_by: {
          id: true,
          display_label: true,
          hfid: true,
          __typename: true,
        },
        ownership: {
          origin: true,
          origin_node: {
            id: true,
            kind: true,
            display_label: true,
            hfid: true,
            is_deleted: true,
          },
          owners: {
            id: true,
            kind: true,
            display_label: true,
            hfid: true,
            is_deleted: true,
          },
        },
        sources: {
          id: true,
          kind: true,
          display_label: true,
          hfid: true,
          is_deleted: true,
        },
      },
    });
  });

  it("should add permissions fields when withPermissions is true", () => {
    // GIVEN
    const attributes: Array<AttributeSchema> = [
      generateAttributeSchema({ name: "test", kind: "Text" }),
    ];

    // WHEN
    const result = addAttributesToRequest(attributes, { withPermissions: true });

    // THEN
    expect(result).toEqual({
      test: {
        id: true,
        value: true,
        permissions: {
          update_value: true,
        },
      },
    });
  });

  it("should add both metadata and permissions fields when both flags are true", () => {
    // GIVEN
    const attributes: Array<AttributeSchema> = [
      generateAttributeSchema({ name: "test", kind: "Text" }),
    ];

    // WHEN
    const result = addAttributesToRequest(attributes, {
      withMetadata: true,
      withPermissions: true,
    });

    // THEN
    expect(result).toEqual({
      test: {
        id: true,
        value: true,
        updated_at: true,
        is_default: true,
        is_from_profile: true,
        is_protected: true,
        source: {
          id: true,
          hfid: true,
          display_label: true,
          __typename: true,
        },
        owner: {
          id: true,
          hfid: true,
          display_label: true,
          __typename: true,
        },
        updated_by: {
          id: true,
          display_label: true,
          hfid: true,
          __typename: true,
        },
        ownership: {
          origin: true,
          origin_node: {
            id: true,
            kind: true,
            display_label: true,
            hfid: true,
            is_deleted: true,
          },
          owners: {
            id: true,
            kind: true,
            display_label: true,
            hfid: true,
            is_deleted: true,
          },
        },
        sources: {
          id: true,
          kind: true,
          display_label: true,
          hfid: true,
          is_deleted: true,
        },
        permissions: {
          update_value: true,
        },
      },
    });
  });
});

describe("addRelationshipsToRequest", () => {
  it("should return base fragment for one-to-one relationship", () => {
    // GIVEN
    const relationships: Array<RelationshipSchema> = [
      generateRelationshipSchema({ name: "test", cardinality: "one" }),
    ];

    // WHEN
    const result = addRelationshipsToRequest(relationships);

    // THEN
    expect(result).toEqual({
      test: {
        node: {
          id: true,
          hfid: true,
          display_label: true,
        },
      },
    });
  });

  it("should return edges fragment for one-to-many relationship", () => {
    // GIVEN
    const relationships: Array<RelationshipSchema> = [
      generateRelationshipSchema({ name: "test", cardinality: "many" }),
    ];

    // WHEN
    const result = addRelationshipsToRequest(relationships);

    // THEN
    expect(result).toEqual({
      test: {
        edges: {
          node: {
            id: true,
            hfid: true,
            display_label: true,
          },
        },
      },
    });
  });

  it("selects the owners and sources of each relationship once, next to its peers, and the metadata of each link, when withMetadata is true", () => {
    // GIVEN
    const relationships: Array<RelationshipSchema> = [
      generateRelationshipSchema({ name: "site", cardinality: "one" }),
      generateRelationshipSchema({ name: "tags", cardinality: "many" }),
    ];

    // WHEN
    const result = addRelationshipsToRequest(relationships, { withMetadata: true });

    // THEN
    const peerWithLinkMetadata = {
      node: {
        id: true,
        hfid: true,
        display_label: true,
      },
      properties: {
        is_protected: true,
        updated_at: true,
        source: {
          id: true,
          hfid: true,
          display_label: true,
          __typename: true,
        },
        owner: {
          id: true,
          hfid: true,
          display_label: true,
          __typename: true,
        },
      },
    };
    const metadataNode = {
      id: true,
      kind: true,
      display_label: true,
      hfid: true,
      is_deleted: true,
    };
    const dataLineage = {
      ownership: {
        origin: true,
        origin_node: metadataNode,
        owners: metadataNode,
      },
      sources: metadataNode,
    };
    expect(result).toEqual({
      site: { ...peerWithLinkMetadata, ...dataLineage },
      tags: { edges: peerWithLinkMetadata, ...dataLineage },
    });
  });

  it("should handle multiple relationships", () => {
    // GIVEN
    const relationships: Array<RelationshipSchema> = [
      generateRelationshipSchema({ name: "one", cardinality: "one" }),
      generateRelationshipSchema({ name: "many", cardinality: "many" }),
    ];

    // WHEN
    const result = addRelationshipsToRequest(relationships);

    // THEN
    expect(result).toEqual({
      one: {
        node: {
          id: true,
          hfid: true,
          display_label: true,
        },
      },
      many: {
        edges: {
          node: {
            id: true,
            hfid: true,
            display_label: true,
          },
        },
      },
    });
  });
});

describe("addFiltersToRequest", () => {
  it("should add partial_match flag and value for text-based value filters", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "name__value", value: "test" }];

    // WHEN
    const result = addFiltersToRequest(filters);

    // THEN
    expect(result).toEqual({
      partial_match: true,
      name__value: "test",
    });
  });

  it("should add partial_match flag and array value for text-based values filters", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "tags__values", value: ["tag1", "tag2"] }];

    // WHEN
    const result = addFiltersToRequest(filters);

    // THEN
    expect(result).toEqual({
      partial_match: true,
      tags__values: ["tag1", "tag2"],
    });
  });

  it("should include isnull filter value without partial_match flag", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "field__isnull", value: true }];

    // WHEN
    const result = addFiltersToRequest(filters);

    // THEN
    expect(result).toEqual({
      field__isnull: true,
    });
  });

  it("should extract IDs from array of objects for ids filters", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "related__ids", value: [{ id: "1" }, { id: "2" }] }];

    // WHEN
    const result = addFiltersToRequest(filters);

    // THEN
    expect(result).toEqual({
      related__ids: ["1", "2"],
    });
  });

  it("should correctly combine multiple filters of different types", () => {
    // GIVEN
    const filters: Filter[] = [
      { name: "name__value", value: "test" },
      { name: "field__isnull", value: true },
      { name: "related__ids", value: [{ id: "1" }] },
    ];

    // WHEN
    const result = addFiltersToRequest(filters);

    // THEN
    expect(result).toEqual({
      partial_match: true,
      name__value: "test",
      field__isnull: true,
      related__ids: ["1"],
    });
  });

  it("should include before filter value without partial_match flag", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "created_at__before", value: "2026-01-01T00:00:00Z" }];

    // WHEN
    const result = addFiltersToRequest(filters);

    // THEN
    expect(result).toEqual({
      created_at__before: "2026-01-01T00:00:00Z",
    });
  });

  it("should include after filter value without partial_match flag", () => {
    // GIVEN
    const filters: Filter[] = [{ name: "created_at__after", value: "2025-01-01T00:00:00Z" }];

    // WHEN
    const result = addFiltersToRequest(filters);

    // THEN
    expect(result).toEqual({
      created_at__after: "2025-01-01T00:00:00Z",
    });
  });

  it("should handle node_metadata prefixed filters", () => {
    // GIVEN
    const filters: Filter[] = [
      { name: "node_metadata__created_at__after", value: "2025-01-01T00:00:00Z" },
      { name: "node_metadata__created_by__ids", value: [{ id: "user-1" }, { id: "user-2" }] },
    ];

    // WHEN
    const result = addFiltersToRequest(filters);

    // THEN
    expect(result).toEqual({
      node_metadata__created_at__after: "2025-01-01T00:00:00Z",
      node_metadata__created_by__ids: ["user-1", "user-2"],
    });
  });

  it("should return empty object for filters with invalid field name format", () => {
    // GIVEN
    const filters: Filter[] = [
      { name: "invalid", value: "test" } as any,
      { name: "also__invalid", value: "test" },
    ];

    // WHEN
    const result = addFiltersToRequest(filters);

    // THEN
    expect(result).toEqual({});
  });
});

describe("addOrderByToRequest", () => {
  it("serializes direction as an unquoted enum the server accepts, not a quoted string", () => {
    // GIVEN
    const sort: Sort[] = [
      { field: "name__value", direction: "ASC" },
      { field: "owner__name__value", direction: "DESC" },
    ];

    // WHEN
    const query = jsonToGraphQLQuery({ q: { __args: addOrderByToRequest(sort) } });

    // THEN
    expect(query).toContain("direction: ASC");
    expect(query).toContain("direction: DESC");
    expect(query).not.toContain('direction: "ASC"');
    expect(query).not.toContain('direction: "DESC"');
  });

  it("passes relationship and node-metadata field keys through verbatim, wrapping only direction", () => {
    // GIVEN
    const sort: Sort[] = [
      { field: "owner__name__value", direction: "ASC" },
      { field: "node_metadata__updated_at", direction: "DESC" },
    ];

    // WHEN
    const { order } = addOrderByToRequest(sort);

    // THEN
    expect(order.by.map((entry) => entry.field)).toEqual([
      "owner__name__value",
      "node_metadata__updated_at",
    ]);
    expect(order.by.every((entry) => entry.direction instanceof EnumType)).toBe(true);
  });
});
