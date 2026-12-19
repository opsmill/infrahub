import {
  type GetRelationshipLineageFromApiParams,
  getRelationshipLineageFromApi,
} from "@/entities/nodes/object/api/get-relationship-lineage-from-api";
import { toDataLineage } from "@/entities/nodes/object/api/node-metadata.mappers";
import type { DataLineage } from "@/entities/nodes/object/domain/model/node-metadata";

export type GetRelationshipLineageParams = GetRelationshipLineageFromApiParams;

export type GetRelationshipLineage = (params: GetRelationshipLineageParams) => Promise<DataLineage>;

export const getRelationshipLineage: GetRelationshipLineage = async (params) => {
  const { data, errors } = await getRelationshipLineageFromApi(params);

  if (errors?.[0]?.message) {
    throw new Error(errors[0].message);
  }

  const { objectKind, objectId, relationshipName } = params;
  const lineage = data[objectKind]?.edges?.[0]?.node[relationshipName];

  if (!lineage) {
    throw new Error(`Cannot find ${objectKind} with id ${objectId}`);
  }

  return toDataLineage(lineage);
};
