import {
  type CalculateBeforeMergeResultFromApiParams,
  calculateBeforeMergeResultFromApi,
} from "@/entities/schema-changes/api/calculate-before-merge-result-from-api";

export type CalculateBeforeMergeResultParams = CalculateBeforeMergeResultFromApiParams;

export interface CalculateBeforeMergeResultResult {
  /** False when a check of the branch was already waiting or running, or when the branch is merging. */
  started: boolean;
}

/** Starts a new check of the merge of the branch into the default branch, unless one already runs. */
export type CalculateBeforeMergeResult = (
  params: CalculateBeforeMergeResultParams
) => Promise<CalculateBeforeMergeResultResult>;

export const calculateBeforeMergeResult: CalculateBeforeMergeResult = async (params) => {
  const { data } = await calculateBeforeMergeResultFromApi(params);

  const calculation = data?.SchemaChangeBeforeMergeResultCalculate;
  if (!calculation) throw new Error("The pre-merge schema checks returned no result.");
  return { started: calculation.started };
};
