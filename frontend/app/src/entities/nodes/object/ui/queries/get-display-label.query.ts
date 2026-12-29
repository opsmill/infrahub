import { queryOptions, useQuery } from "@tanstack/react-query";

import type { ContextParams } from "@/shared/api/types";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { useSourceBranch } from "@/entities/branches/ui/queries/source-branch.query";
import { getNodeLabelFromApi } from "@/entities/nodes/object/api/get-display-label-from-api";
import type { NodeCore } from "@/entities/nodes/object/domain/model/node";

type NodeLabelProps = {
  objectId?: string | null;
  kind: string;
  enabled?: boolean;
  branch?: string | null;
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
  const { status } = useSourceBranch(enabled === false ? undefined : branch);

  // A historical record can name a branch deleted since; querying it would only return a 404.
  const isBranchMissing = !!branch && status !== "available";

  const { data, isPending, error } = useQuery(
    getNodeLabelQueryOptions({
      objectId,
      kind,
      enabled: (enabled ?? true) && !isBranchMissing,
      branchName: branch ?? currentBranch.name,
      atDate: atDate ?? timeMachineDate,
    })
  );

  if (isBranchMissing) {
    if (status === "checking") return { data: null, isPending: true, error: null };
    return {
      data: null,
      isPending: false,
      error: new Error(`Branch ${branch} is unavailable`),
    };
  }

  return {
    data: data?.data?.[kind]?.edges?.[0]?.node ?? null,
    isPending,
    error,
  };
};
