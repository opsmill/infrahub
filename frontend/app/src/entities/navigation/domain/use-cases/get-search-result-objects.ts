import type { ContextParams } from "@/shared/api/types";

import { getSearchResultObjectsFromApi } from "@/entities/navigation/api/get-search-result-objects-from-api";
import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

export interface GetSearchResultObjectsParams extends ContextParams {
  objectKind: string;
  objectSchema: ModelSchema;
  objectIds: string[];
}

export type GetSearchResultObjectsResult = NodeObjectWithMetadata[];

export type GetSearchResultObjects = (
  params: GetSearchResultObjectsParams
) => Promise<GetSearchResultObjectsResult>;

/** Returns the nodes of one kind found among the given ids, in the order the server sends them. */
export const getSearchResultObjects: GetSearchResultObjects = async ({
  objectKind,
  objectSchema,
  objectIds,
  branchName,
  atDate,
}) => {
  const { data } = await getSearchResultObjectsFromApi({
    objectKind,
    objectIds,
    attributes: objectSchema.attributes ?? [],
    relationships: (objectSchema.relationships ?? []).filter(
      ({ cardinality }) => cardinality === "one"
    ),
    branchName,
    atDate,
  });

  return data[objectKind]?.edges?.map((edge: { node: NodeObjectWithMetadata }) => edge.node) ?? [];
};
