import type { AddAttributesToRequestOptions } from "@/shared/api/graphql/utils";
import type { ContextParams, PaginationParams } from "@/shared/api/types";
import { DEFAULT_PAGE_SIZE } from "@/shared/utils/pagination";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { getObjectsFromApi } from "@/entities/nodes/object/api/get-objects-from-api";
import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import {
  getObjectListFields,
  type ObjectListFieldsParams,
} from "@/entities/nodes/object/domain/rules/get-object-list-fields";
import type { Sort } from "@/entities/nodes/sort/domain/model/sort";

export type GetObjectsParams = ContextParams &
  PaginationParams &
  ObjectListFieldsParams & {
    filters?: Array<Filter>;
    sort?: Array<Sort> | null;
    attributesOptions?: AddAttributesToRequestOptions;
    relationshipsOptions?: AddAttributesToRequestOptions;
  };

export type GetObjects = (args: GetObjectsParams) => Promise<Array<NodeObject>>;

export const getObjects: GetObjects = async ({
  schema,
  limit = DEFAULT_PAGE_SIZE,
  offset,
  branchName,
  atDate,
  filters,
  sort,
  revealedFields,
  getAttributesVisible,
  getRelationshipsVisible,
  attributesOptions,
  relationshipsOptions,
}) => {
  const { attributes, relationships } = getObjectListFields({
    schema,
    revealedFields,
    getAttributesVisible,
    getRelationshipsVisible,
  });

  const schemaKind = schema.kind as string;

  const { data, errors } = await getObjectsFromApi({
    schemaKind,
    attributes,
    relationships,
    limit,
    offset,
    branchName,
    atDate,
    filters,
    sort,
    attributesOptions,
    relationshipsOptions,
  });

  if (errors) {
    throw new Error(errors.map((e) => e.message).join("; "));
  }

  return data[schemaKind]?.edges?.map(({ node }: { node: NodeObject }) => node) ?? [];
};
