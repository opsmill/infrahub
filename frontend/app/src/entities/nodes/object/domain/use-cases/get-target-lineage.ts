import {
  type GetTargetLineageFromApiParams,
  getTargetLineageFromApi,
} from "@/entities/nodes/object/api/get-target-lineage-from-api";
import { toTargetLineage } from "@/entities/nodes/object/api/node-metadata.mappers";
import type { TargetLineage } from "@/entities/nodes/object/domain/model/node-metadata";

export type GetTargetLineageParams = GetTargetLineageFromApiParams;

export type GetTargetLineageResult = TargetLineage;

export async function getTargetLineage(
  params: GetTargetLineageParams
): Promise<GetTargetLineageResult> {
  const { data, errors } = await getTargetLineageFromApi(params);

  if (errors?.[0]?.message) {
    throw new Error(errors[0].message);
  }

  const { objectKind, objectId } = params;
  const edge = data[objectKind]?.edges?.[0];

  if (!edge) {
    throw new Error(`Cannot find ${objectKind} with id ${objectId}`);
  }

  return toTargetLineage(edge.node_metadata ?? {});
}
