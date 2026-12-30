import { infiniteQueryOptions, useInfiniteQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { ContextParams, InfiniteQueryConfig, PaginationParams } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetTreeNodesByParentParams,
  getTreeNodesByParent,
} from "@/entities/nodes/hierarchy/domain/use-cases/get-tree-nodes-by-parent";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

// Page size for tree node queries — a UI pagination concern; passed to the domain as `limit`.
const TREE_NODES_PAGE_SIZE = 80;

export type GetTreeNodesByParentQueryOptionsParams = Omit<
  GetTreeNodesByParentParams,
  keyof PaginationParams
>;

export function getTreeNodesByParentInfiniteQueryOptions(
  params: GetTreeNodesByParentQueryOptionsParams
) {
  return infiniteQueryOptions({
    queryKey: objectQueryKeys.tree(params),
    queryFn: async ({ pageParam }) => {
      return getTreeNodesByParent({
        ...params,
        limit: TREE_NODES_PAGE_SIZE,
        offset: pageParam,
      });
    },
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
    initialPageParam: 0,
    getNextPageParam: (lastPage, _, lastPageParam) => {
      if (lastPage.length < TREE_NODES_PAGE_SIZE) {
        return;
      }
      return lastPageParam + TREE_NODES_PAGE_SIZE;
    },
  });
}

export type UseGetTreeNodesByParentConfig = InfiniteQueryConfig<
  typeof getTreeNodesByParentInfiniteQueryOptions
>;

export function useGetTreeNodesByParent(
  params: Omit<GetTreeNodesByParentQueryOptionsParams, keyof ContextParams>,
  config?: UseGetTreeNodesByParentConfig
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useInfiniteQuery({
    ...getTreeNodesByParentInfiniteQueryOptions({
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      ...params,
    }),
    ...config,
  });
}
