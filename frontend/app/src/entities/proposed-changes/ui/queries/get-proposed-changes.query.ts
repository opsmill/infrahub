import { infiniteQueryOptions, useInfiniteQuery } from "@tanstack/react-query";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { PaginationParams } from "@/shared/api/types";
import { calculateDynamicPageSize, DEFAULT_PAGE_SIZE } from "@/shared/utils/pagination";

import { getObjectListFields } from "@/entities/nodes/object/domain/rules/get-object-list-fields";
import { getNames } from "@/entities/nodes/object/ui/queries/object.query-keys";
import {
  type GetProposedChangesParams,
  getProposedChanges,
} from "@/entities/proposed-changes/domain/use-cases/get-proposed-changes";
import { proposedChangesQueryKeys } from "@/entities/proposed-changes/ui/queries/proposed-changes.query-keys";

type GetProposedChangesInfiniteQueryOptionsParams = Omit<
  GetProposedChangesParams,
  keyof PaginationParams
>;

export function getProposedChangesInfiniteQueryOptions(
  params: GetProposedChangesInfiniteQueryOptionsParams
) {
  const { attributes, relationships } = getObjectListFields(params);

  return infiniteQueryOptions({
    queryKey: proposedChangesQueryKeys.list({
      ...params,
      request: { attributes: getNames(attributes), relationships: getNames(relationships) },
    }),
    queryFn: ({ pageParam }: { pageParam: { offset: number; limit: number } }) => {
      return getProposedChanges({
        ...params,
        offset: pageParam.offset,
        limit: pageParam.limit,
      });
    },
    staleTime: DISPLAY_QUERY_STALE_TIME_MS,
    initialPageParam: { offset: 0, limit: DEFAULT_PAGE_SIZE },
    getNextPageParam: (lastPage, allPages, lastPageParam) => {
      if (lastPage.items.length < lastPageParam.limit) {
        return;
      }

      const totalCount = allPages[0]?.count ?? 0;
      const pageSize = totalCount > 0 ? calculateDynamicPageSize(totalCount) : DEFAULT_PAGE_SIZE;

      return {
        offset: lastPageParam.offset + lastPageParam.limit,
        limit: pageSize,
      };
    },
  });
}

export function useGetProposedChanges(params: GetProposedChangesInfiniteQueryOptionsParams) {
  return useInfiniteQuery(getProposedChangesInfiniteQueryOptions(params));
}
