import { getValidatorsFromApi } from "@/entities/diff/api/get-validators-from-api";
import { hasId } from "@/entities/diff/domain/rules/check";

export type GetValidatorsParams = { proposedChangeId: string };

export const getValidators = async ({ proposedChangeId }: GetValidatorsParams) => {
  const { data, error } = await getValidatorsFromApi({ id: proposedChangeId });

  if (error) throw error;

  return data.CoreValidator.edges
    .map((edge) => edge.node)
    .filter(hasId)
    .filter((validator) => validator.__typename !== "CoreSchemaValidator");
};

type GetValidatorsResult = Awaited<ReturnType<typeof getValidators>>;
export type ValidatorItem = GetValidatorsResult[number];
