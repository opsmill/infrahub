import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { GENERATOR_DEFINITION_KIND } from "@/entities/generators/domain/model/generator";
import { generatorsQueryKeys } from "@/entities/generators/ui/queries/generator.query-keys";
import {
  type GetDefinitionsTargetingNodeParams,
  getDefinitionsTargetingNode,
} from "@/entities/groups/domain/use-cases/get-definitions-targeting-node";

type GetNodeGeneratorDefinitionsParams = Omit<GetDefinitionsTargetingNodeParams, "definitionKind">;

export function getNodeGeneratorDefinitionsQueryOptions(params: GetNodeGeneratorDefinitionsParams) {
  return queryOptions({
    queryKey: generatorsQueryKeys.nodeDefinitions(params),
    queryFn: () =>
      getDefinitionsTargetingNode({ ...params, definitionKind: GENERATOR_DEFINITION_KIND }),
  });
}

export function useGetNodeGeneratorDefinitions(
  params: Omit<GetNodeGeneratorDefinitionsParams, keyof ContextParams>,
  config?: QueryConfig<typeof getNodeGeneratorDefinitionsQueryOptions>
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery({
    ...getNodeGeneratorDefinitionsQueryOptions({
      ...params,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    }),
    ...config,
  });
}
