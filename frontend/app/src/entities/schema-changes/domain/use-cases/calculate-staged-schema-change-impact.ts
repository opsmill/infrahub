import {
  type CalculateStagedSchemaChangeImpactFromApiParams,
  calculateStagedSchemaChangeImpactFromApi,
} from "@/entities/schema-changes/api/calculate-staged-schema-change-impact-from-api";

export type CalculateStagedSchemaChangeImpactParams =
  CalculateStagedSchemaChangeImpactFromApiParams;

/** Starts a new calculation of the impact of the staged schema change and gives the ID of its task. */
export type CalculateStagedSchemaChangeImpact = (
  params: CalculateStagedSchemaChangeImpactParams
) => Promise<string | null>;

export const calculateStagedSchemaChangeImpact: CalculateStagedSchemaChangeImpact = async (
  params
) => {
  const { data } = await calculateStagedSchemaChangeImpactFromApi(params);

  return data?.SchemaChangeStagedImpactCalculate?.task?.id ?? null;
};
