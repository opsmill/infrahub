import { mapToBeforeMergeResult } from "@/entities/schema-changes/api/before-merge-result.mappers";
import {
  type GetBeforeMergeResultFromApiParams,
  getBeforeMergeResultFromApi,
} from "@/entities/schema-changes/api/get-before-merge-result-from-api";
import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type GetBeforeMergeResultParams = GetBeforeMergeResultFromApiParams;

/** The last check of a merge of the branch into the default branch, or null when none is stored. */
export type GetBeforeMergeResult = (
  params: GetBeforeMergeResultParams
) => Promise<BeforeMergeResult | null>;

export const getBeforeMergeResult: GetBeforeMergeResult = async (params) => {
  const { data, errors } = await getBeforeMergeResultFromApi(params);
  throwOnGraphQLErrors(errors);

  const result = data?.InfrahubSchemaChangeBeforeMergeResult;
  return result ? mapToBeforeMergeResult(result) : null;
};
