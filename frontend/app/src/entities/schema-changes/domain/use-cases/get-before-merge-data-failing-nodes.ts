import { mapToBeforeMergeDataFailingNodes } from "@/entities/schema-changes/api/before-merge-result.mappers";
import {
  type GetBeforeMergeDataFailingNodesFromApiParams,
  getBeforeMergeDataFailingNodesFromApi,
} from "@/entities/schema-changes/api/get-before-merge-data-failing-nodes-from-api";
import { BeforeMergeResultReplacedError } from "@/entities/schema-changes/domain/model/before-merge-result-replaced-error";
import type { FailingNodes } from "@/entities/schema-changes/domain/model/schema-change";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export interface GetBeforeMergeDataFailingNodesParams
  extends GetBeforeMergeDataFailingNodesFromApiParams {
  /** The result that the validation belongs to. */
  resultId: string;
}

/**
 * A page of the objects that fail one data validation of the merge check. Throws
 * BeforeMergeResultReplacedError when a newer check replaced the result.
 */
export type GetBeforeMergeDataFailingNodes = (
  params: GetBeforeMergeDataFailingNodesParams
) => Promise<FailingNodes>;

export const getBeforeMergeDataFailingNodes: GetBeforeMergeDataFailingNodes = async ({
  resultId,
  ...params
}) => {
  const { data, errors } = await getBeforeMergeDataFailingNodesFromApi(params);
  throwOnGraphQLErrors(errors);

  const page = data ? mapToBeforeMergeDataFailingNodes(data) : null;
  if (!page) {
    throw new Error("The check of the merge no longer has this validation. Check again.");
  }
  if (page.resultId !== resultId) throw new BeforeMergeResultReplacedError();
  return page.failingNodes;
};
