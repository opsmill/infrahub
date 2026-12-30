import { mapToBeforeMergeFailingNodes } from "@/entities/schema-changes/api/before-merge-result.mappers";
import {
  type BeforeMergeFailingNodesPageParams,
  getBeforeMergeDataFailingNodesFromApi,
  getBeforeMergeFailingNodesFromApi,
} from "@/entities/schema-changes/api/get-before-merge-failing-nodes-from-api";
import { BeforeMergeResultReplacedError } from "@/entities/schema-changes/domain/model/before-merge-result-replaced-error";
import type { FailingNodes } from "@/entities/schema-changes/domain/model/schema-change";

export interface GetBeforeMergeFailingNodesParams extends BeforeMergeFailingNodesPageParams {
  /** The result that the validation belongs to. */
  resultId: string;
  source: { kind: "data" } | { kind: "step"; position: number };
}

/**
 * A page of the objects that fail one validation in the merge check. Throws
 * BeforeMergeResultReplacedError when a newer check replaced the result.
 */
export type GetBeforeMergeFailingNodes = (
  params: GetBeforeMergeFailingNodesParams
) => Promise<FailingNodes>;

export const getBeforeMergeFailingNodes: GetBeforeMergeFailingNodes = async ({
  resultId,
  source,
  ...params
}) => {
  const { data } =
    source.kind === "step"
      ? await getBeforeMergeFailingNodesFromApi({ ...params, stepPosition: source.position })
      : await getBeforeMergeDataFailingNodesFromApi(params);

  const page = data ? mapToBeforeMergeFailingNodes(data) : null;
  if (page?.resultId !== resultId) throw new BeforeMergeResultReplacedError();
  if (!page.failingNodes) {
    throw new Error("The pre-merge schema checks no longer include this validation. Check again.");
  }
  return page.failingNodes;
};
