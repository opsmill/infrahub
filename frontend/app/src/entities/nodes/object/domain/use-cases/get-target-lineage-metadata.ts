import {
  type GetTargetLineageMetadataFromApiParams,
  getTargetLineageMetadataFromApi,
} from "@/entities/nodes/object/api/get-target-lineage-metadata-from-api";
import { toTargetLineageMetadata } from "@/entities/nodes/object/api/node-metadata.mappers";
import type { TargetLineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";

export type GetTargetLineageMetadataParams = GetTargetLineageMetadataFromApiParams;

export type GetTargetLineageMetadataResult = TargetLineageMetadata;

export async function getTargetLineageMetadata(
  params: GetTargetLineageMetadataParams
): Promise<GetTargetLineageMetadataResult> {
  const { data, errors } = await getTargetLineageMetadataFromApi(params);

  if (errors?.[0]?.message) {
    throw new Error(errors[0].message);
  }

  const { objectKind, objectId } = params;
  const edge = data[objectKind]?.edges?.[0];

  if (!edge) {
    throw new Error(`Cannot find ${objectKind} with id ${objectId}`);
  }

  return toTargetLineageMetadata(edge.node_metadata ?? {});
}
