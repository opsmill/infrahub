import { queryOptions, useQuery } from "@tanstack/react-query";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { ContextParams } from "@/shared/api/types";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { useSourceBranch } from "@/entities/branches/ui/queries/source-branch.query";
import { getNodeLabelFromApi } from "@/entities/nodes/object/api/get-display-label-from-api";
import type { NodeCore } from "@/entities/nodes/object/domain/model/node";

export type NodeLabelBranch = string | ReturnType<typeof useSourceBranch>["labelBranch"];

type NodeLabelProps = {
  objectId?: string | null;
  kind: string;
  enabled?: boolean;
  branch?: NodeLabelBranch;
  atDate?: Date | null;
};

export function getNodeLabelQueryOptions({
  objectId,
  kind,
  enabled,
  branchName,
  atDate,
}: NodeLabelProps & ContextParams) {
  return queryOptions({
    queryKey: [branchName, atDate, "display-label", objectId, kind],
    queryFn: () => {
      return getNodeLabelFromApi({
        objectId,
        kind,
        branchName,
        atDate,
      });
    },
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
    enabled,
  });
}

type NodeLabelResult = {
  data: NodeCore | null;
  isPending: boolean;
  error: Error | null;
};

export const useNodeLabel = ({
  objectId,
  kind,
  enabled,
  branch,
  atDate,
}: NodeLabelProps): NodeLabelResult => {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();
  const lookup = useSourceBranch(
    enabled !== false && typeof branch === "string" ? branch : undefined
  );
  const status = typeof branch === "string" ? lookup.status : branch?.status;
  const branchName = typeof branch === "string" ? branch : branch?.name;

  // A historical record can name a branch deleted since; querying it would only return a 404.
  const isBranchMissing = !!branch && status !== "available";

  const { data, isPending, error } = useQuery(
    getNodeLabelQueryOptions({
      objectId,
      kind,
      enabled: (enabled ?? true) && !isBranchMissing,
      branchName: branchName ?? currentBranch.name,
      atDate: atDate ?? timeMachineDate,
    })
  );

  if (isBranchMissing) {
    if (status === "checking") return { data: null, isPending: true, error: null };
    return {
      data: null,
      isPending: false,
      error: new Error(`Branch ${branchName} is unavailable`),
    };
  }

  return {
    data: data?.data?.[kind]?.edges?.[0]?.node ?? null,
    isPending,
    error,
  };
};
