import type { ContextParams } from "@/shared/api/types";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { getAttributesVisibleInDetailedView } from "@/entities/nodes/object/domain/rules/get-attributes-visible-in-detailed-view";
import { getRelationshipsVisibleInDetailedView } from "@/entities/nodes/object/domain/rules/get-relationships-visible-in-detailed-view";
import type { Sort } from "@/entities/nodes/sort/domain/model/sort";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";

export interface ObjectKeysBaseParams extends ContextParams {
  objectKind: string;
}

export interface ObjectListKeysParams extends ObjectKeysBaseParams {
  filters?: Filter[];
  sort?: Sort[] | null;
  revealedFields?: readonly string[];
}

export interface ObjectDetailKeysParams extends ObjectKeysBaseParams {
  objectId: string;
  objectSchema?: ModelSchema;
  getAttributesVisible?: (attributes: AttributeSchema[]) => AttributeSchema[];
  getRelationshipsVisible?: (relationships: RelationshipSchema[]) => RelationshipSchema[];
}

export interface RelationshipLineageMetadataKeysParams extends ObjectKeysBaseParams {
  objectId: string;
  relationshipName: string;
}

export interface ObjectConvertFieldsMappingKeysParams extends ContextParams {
  sourceKind: string;
  targetKind: string;
}

export interface ObjectTreeKeysParams extends ObjectKeysBaseParams {
  parentObjectId?: string | null;
}

export const objectQueryKeys = {
  all: ["objects"] as const,
  allWithContext: ({ branchName, atDate }: ContextParams) =>
    [...objectQueryKeys.all, branchName, atDate] as const,
  lists: (params: ObjectKeysBaseParams) =>
    [...objectQueryKeys.allWithContext(params), params.objectKind] as const,
  convert: (params: ObjectConvertFieldsMappingKeysParams) =>
    [
      ...objectQueryKeys.lists({ ...params, objectKind: params.sourceKind }),
      "fields-mapping-type-conversion",
      params.targetKind,
    ] as const,
  count: (params: ObjectListKeysParams) =>
    [...objectQueryKeys.lists(params), "count", params.filters] as const,
  // A revealed field widens the GraphQL selection set, so it must be part of the key or a reveal
  // would read a page cached without that field. The spread is conditional on purpose: it keeps the
  // key byte-identical for callers that never reveal anything, so no cache is invalidated.
  // `count` needs no equivalent: the count query selects no fields.
  list: (params: ObjectListKeysParams) =>
    [
      ...objectQueryKeys.lists(params),
      params.filters,
      params.sort,
      ...(params.revealedFields?.length ? [params.revealedFields] : []),
    ] as const,
  profiles: (params: ObjectKeysBaseParams) =>
    [...objectQueryKeys.lists(params), "profiles"] as const,
  detail: (params: ObjectDetailKeysParams) =>
    [
      ...objectQueryKeys.lists(params),
      params.objectId,
      ...getAttributesKey(params),
      ...getRelationshipsKey(params),
    ] as const,
  ancestors: (params: ObjectDetailKeysParams) =>
    [...objectQueryKeys.detail(params), "ancestors"] as const,
  metadata: (params: ObjectDetailKeysParams) =>
    [...objectQueryKeys.lists(params), params.objectId, "metadata"] as const,
  targetLineageMetadata: (params: ObjectDetailKeysParams) =>
    [...objectQueryKeys.lists(params), params.objectId, "target-lineage"] as const,
  permissions: (params: ObjectDetailKeysParams) =>
    [...objectQueryKeys.lists(params), params.objectId, "permissions"] as const,
  relationshipLineageMetadata: (params: RelationshipLineageMetadataKeysParams) =>
    [
      ...objectQueryKeys.lists(params),
      params.objectId,
      params.relationshipName,
      "lineage",
    ] as const,
  tree: ({ parentObjectId, ...params }: ObjectTreeKeysParams) =>
    [...objectQueryKeys.lists(params), "tree", parentObjectId] as const,
};

const getAttributesKey = (params: ObjectDetailKeysParams) => {
  if (!params?.objectSchema?.attributes) {
    return [];
  }

  const getAttributes = params?.getAttributesVisible ?? getAttributesVisibleInDetailedView;

  return getAttributes(params.objectSchema.attributes).map((attribute) => {
    return attribute.name;
  });
};

const getRelationshipsKey = (params: ObjectDetailKeysParams) => {
  if (!params?.objectSchema?.relationships) {
    return [];
  }

  const getRelationships = params?.getRelationshipsVisible ?? getRelationshipsVisibleInDetailedView;

  return getRelationships(params.objectSchema.relationships).map((relationship) => {
    return relationship.name;
  });
};
