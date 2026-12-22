import {
  type GetRelationshipLineageMetadataFromApiParams,
  getRelationshipLineageMetadataFromApi,
} from "@/entities/nodes/object/api/get-relationship-lineage-metadata-from-api";
import { toLineageMetadata } from "@/entities/nodes/object/api/node-metadata.mappers";
import type { LineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";

export type GetRelationshipLineageMetadataParams = GetRelationshipLineageMetadataFromApiParams;

export type GetRelationshipLineageMetadata = (
  params: GetRelationshipLineageMetadataParams
) => Promise<LineageMetadata>;

export const getRelationshipLineageMetadata: GetRelationshipLineageMetadata = async (params) => {
  const { data, errors } = await getRelationshipLineageMetadataFromApi(params);

  if (errors?.[0]?.message) {
    throw new Error(errors[0].message);
  }

  const { objectKind, objectId, relationshipName } = params;
  const lineage = data[objectKind]?.edges?.[0]?.node?.[relationshipName];

  if (!lineage) {
    throw new Error(`Cannot find ${objectKind} with id ${objectId}`);
  }

  return toLineageMetadata(lineage);
};
