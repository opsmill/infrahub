import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetNodeCheckDefinitionsParams,
  getNodeCheckDefinitions,
} from "@/entities/checks/domain/use-cases/get-node-check-definitions";
import { checksQueryKeys } from "@/entities/checks/ui/queries/check.query-keys";

export function getNodeCheckDefinitionsQueryOptions(params: GetNodeCheckDefinitionsParams) {
  return queryOptions({
    queryKey: checksQueryKeys.nodeDefinitions(params),
    queryFn: () => getNodeCheckDefinitions(params),
  });
}

export function useGetNodeCheckDefinitions(
  params: Omit<GetNodeCheckDefinitionsParams, keyof ContextParams>,
  config?: QueryConfig<typeof getNodeCheckDefinitionsQueryOptions>
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery({
    ...getNodeCheckDefinitionsQueryOptions({
      ...params,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    }),
    ...config,
  });
}
