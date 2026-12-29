import { queryOptions, useQuery } from "@tanstack/react-query";

import type { ContextParams, QueryConfig } from "@/shared/api/types";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { relationshipsQueryKeys } from "@/entities/nodes/relationships/ui/queries/relationships.query-keys";
import {
  REPOSITORY_KIND,
  REPOSITORY_OBJECTS_TAB,
} from "@/entities/repository/domain/model/repository";
import {
  type GetRepositoryGroupParams,
  getRepositoryGroup,
} from "@/entities/repository/domain/use-cases/get-repository-group";

export function getRepositoryGroupQueryOption({ branchName, nodeId }: GetRepositoryGroupParams) {
  return queryOptions({
    queryKey: relationshipsQueryKeys.lists({
      branchName,
      atDate: null,
      objectKind: REPOSITORY_KIND,
      objectId: nodeId,
      relationshipName: REPOSITORY_OBJECTS_TAB,
    }),
    queryFn: () => getRepositoryGroup({ branchName, nodeId }),
  });
}

export type useGetRepositoryGroupOptions = QueryConfig<typeof getRepositoryGroupQueryOption>;

export function useGetRepositoryGroup(
  params: Omit<GetRepositoryGroupParams, keyof ContextParams>,
  config: useGetRepositoryGroupOptions = {}
) {
  const { currentBranch } = useCurrentBranch();

  return useQuery({
    ...getRepositoryGroupQueryOption({ ...params, branchName: currentBranch.name }),
    ...config,
  });
}
