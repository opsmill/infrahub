import type { CheckType } from "@/shared/api/graphql/generated/types";

import { runCheckFromApi } from "@/entities/diff/api/run-check-from-api";

export type RunCheckParams = {
  proposedChangeId: string;
  checkType: CheckType;
  /** Run only the checks whose latest result failed or did not finish; artifact and user checks only. */
  retryFailedOnly?: boolean;
  /** Limit the run to one artifact validator or user validator of the proposed change. */
  validatorId?: string;
  /** Limit the run to the targets or members of these checks of `validatorId`. */
  checkIds?: string[];
};
export type RunCheck = (params: RunCheckParams) => Promise<void>;

export const runCheck: RunCheck = async (params) => {
  const { data } = await runCheckFromApi(params);
  if (!data?.CoreProposedChangeRunCheck?.ok) {
    throw new Error("The server did not accept the request.");
  }
};
