import {
  type CalculateBeforeMergeResultFromApiParams,
  calculateBeforeMergeResultFromApi,
} from "@/entities/schema-changes/api/calculate-before-merge-result-from-api";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type CalculateBeforeMergeResultParams = CalculateBeforeMergeResultFromApiParams;

/** Starts a new check of the merge of the branch into the default branch, unless one already runs. */
export type CalculateBeforeMergeResult = (
  params: CalculateBeforeMergeResultParams
) => Promise<void>;

export const calculateBeforeMergeResult: CalculateBeforeMergeResult = async (params) => {
  const { errors } = await calculateBeforeMergeResultFromApi(params);
  throwOnGraphQLErrors(errors);
};
