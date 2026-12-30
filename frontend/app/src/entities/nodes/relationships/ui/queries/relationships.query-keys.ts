import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import {
  type ObjectDetailKeysParams,
  type ObjectListRequest,
  objectQueryKeys,
} from "@/entities/nodes/object/ui/queries/object.query-keys";

export interface RelationshipKeysBaseParams extends ObjectDetailKeysParams {
  relationshipName: string;
}

export interface RelationshipListKeysParams extends RelationshipKeysBaseParams {
  filters?: Filter[];
  request: ObjectListRequest;
}

export interface RelationshipCountKeysParams extends RelationshipKeysBaseParams {
  queryFilter?: string;
}

export interface RelationshipDetailKeysParams extends RelationshipKeysBaseParams {
  relationshipId: string;
}

export const relationshipsQueryKeys = {
  lists: ({ relationshipName, ...params }: RelationshipKeysBaseParams) =>
    [...objectQueryKeys.detail(params), relationshipName] as const,
  list: ({ filters, request, ...params }: RelationshipListKeysParams) =>
    [...relationshipsQueryKeys.lists(params), { filters, request }] as const,
  count: ({ queryFilter, ...params }: RelationshipCountKeysParams) =>
    [...relationshipsQueryKeys.lists(params), "count", { queryFilter }] as const,
  properties: ({ relationshipId, ...params }: RelationshipDetailKeysParams) =>
    [...relationshipsQueryKeys.lists(params), relationshipId, "properties"] as const,
};
