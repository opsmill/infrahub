import { mapToBeforeMergeFailingNodes } from "@/entities/schema-changes/api/before-merge-result.mappers";
import {
  type GetBeforeMergeFailingNodesFromApiParams,
  getBeforeMergeFailingNodesFromApi,
} from "@/entities/schema-changes/api/get-before-merge-failing-nodes-from-api";
import type { FailingNodes } from "@/entities/schema-changes/domain/model/schema-change";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type GetBeforeMergeFailingNodesParams = GetBeforeMergeFailingNodesFromApiParams;

/** A page of the objects of the default branch that fail one validation of the merge check. */
export type GetBeforeMergeFailingNodes = (
  params: GetBeforeMergeFailingNodesParams
) => Promise<FailingNodes>;

export const getBeforeMergeFailingNodes: GetBeforeMergeFailingNodes = async (params) => {
  const { data, errors } = await getBeforeMergeFailingNodesFromApi(params);
  throwOnGraphQLErrors(errors);

  const page = data ? mapToBeforeMergeFailingNodes(data) : null;
  if (!page) {
    throw new Error("The check of the merge no longer has this validation. Check again.");
  }
  return page;
};
