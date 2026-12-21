import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetTargetLineageParams,
  getTargetLineage,
} from "@/entities/nodes/object/domain/use-cases/get-target-lineage";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

function getTargetLineageQueryOptions(params: GetTargetLineageParams) {
  return queryOptions({
    queryKey: objectQueryKeys.targetLineage(params),
    queryFn: () => getTargetLineage(params),
  });
}

export function useGetTargetLineage(params: Omit<GetTargetLineageParams, keyof ContextParams>) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery(
    getTargetLineageQueryOptions({
      ...params,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    })
  );
}
