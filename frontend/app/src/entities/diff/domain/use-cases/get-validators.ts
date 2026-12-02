import { getValidatorsFromApi } from "@/entities/diff/api/get-validators-from-api";

export type GetValidatorsParams = { proposedChangeId: string };

const hasId = <T extends { id: string | null }>(
  node: T | null | undefined
): node is T & { id: string } => !!node?.id;

export const getValidators = async ({ proposedChangeId }: GetValidatorsParams) => {
  const { data, error } = await getValidatorsFromApi({ id: proposedChangeId });

  if (error) throw error;

  return data.CoreValidator.edges.map((edge) => edge.node).filter(hasId);
};

export type GetValidatorsResult = Awaited<ReturnType<typeof getValidators>>;
