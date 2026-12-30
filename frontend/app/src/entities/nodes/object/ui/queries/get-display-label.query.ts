import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { ContextParams } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { useBranchExists } from "@/entities/branches/ui/hooks/use-branch-exists";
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
  const timeMachineDate = useAtomValue(datetimeAtom);
  const branchExists = useBranchExists(branch ?? undefined);

  // A historical record can name a branch deleted since; querying it would only return a 404.
  const isBranchMissing = !!branch && !branchExists;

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
    // The query never runs for a missing branch, so it is reported as settled instead of pending forever.
    return {
      data: null,
      isPending: false,
      error: new Error(`Branch ${branch} no longer exists`),
    };
  }

  return {
    data: data?.data?.[kind]?.edges?.[0]?.node ?? null,
    isPending,
    error,
  };
};
