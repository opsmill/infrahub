import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { CHECK_DEFINITION_KIND } from "@/entities/checks/domain/model/check-definition";
import { checksQueryKeys } from "@/entities/checks/ui/queries/check.query-keys";
import {
  type GetDefinitionsTargetingNodeParams,
  getDefinitionsTargetingNode,
} from "@/entities/groups/domain/use-cases/get-definitions-targeting-node";

type GetNodeCheckDefinitionsParams = Omit<GetDefinitionsTargetingNodeParams, "definitionKind">;

export function getNodeCheckDefinitionsQueryOptions(params: GetNodeCheckDefinitionsParams) {
  return queryOptions({
    queryKey: checksQueryKeys.nodeDefinitions(params),
    queryFn: () =>
      getDefinitionsTargetingNode({ ...params, definitionKind: CHECK_DEFINITION_KIND }),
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
