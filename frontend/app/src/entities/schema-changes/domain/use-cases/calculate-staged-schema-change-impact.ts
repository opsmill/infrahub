import {
  type CalculateStagedSchemaChangeImpactFromApiParams,
  calculateStagedSchemaChangeImpactFromApi,
} from "@/entities/schema-changes/api/calculate-staged-schema-change-impact-from-api";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type CalculateStagedSchemaChangeImpactParams =
  CalculateStagedSchemaChangeImpactFromApiParams;

/** Starts a new calculation of the impact of the staged schema change and gives the ID of its task. */
export type CalculateStagedSchemaChangeImpact = (
  params: CalculateStagedSchemaChangeImpactParams
) => Promise<string | null>;

export const calculateStagedSchemaChangeImpact: CalculateStagedSchemaChangeImpact = async (
  params
) => {
  const { data, errors } = await calculateStagedSchemaChangeImpactFromApi(params);
  throwOnGraphQLErrors(errors);

  return data?.SchemaChangeStagedImpactCalculate?.task?.id ?? null;
};
