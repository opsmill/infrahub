import { useInfiniteQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams, InfiniteQueryConfig, PaginationParams } from "@/shared/api/types";
import {
  infiniteQueryOptionsWithOptimizedPageSize,
  type OptimizedPageSizeConfig,
} from "@/shared/libs/react-query/infinite-query-options-with-optimized-page-size";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import {
  type GetRelationshipsParams,
  getRelationships,
} from "@/entities/nodes/relationships/domain/use-cases/get-relationships";

export type GetRelationshipsQueryParams = Omit<GetRelationshipsParams, keyof PaginationParams>;

export function getRelationshipsInfiniteQueryOptions(
  { peer, search, branchName, atDate, filterQuery, additionalFields }: GetRelationshipsQueryParams,
  config?: OptimizedPageSizeConfig
) {
  return infiniteQueryOptionsWithOptimizedPageSize(
    {
      queryKey: [
        ...objectQueryKeys.allWithContext({ branchName, atDate }),
        "relationships",
        peer,
        search,
        filterQuery,
        additionalFields,
      ],
      queryFn: ({ pageParam }) => {
        return getRelationships({
          peer,
          offset: pageParam.offset,
          limit: pageParam.limit,
          search,
          filterQuery,
          additionalFields,
          branchName,
          atDate,
        });
      },
    },
    config
  );
}

export function useRelationships(
  params: Omit<GetRelationshipsParams, keyof ContextParams>,
  config?: InfiniteQueryConfig<typeof getRelationshipsInfiniteQueryOptions>
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  const isEnabled = typeof config?.enabled === "boolean" ? config.enabled : undefined;
  const search = params.search?.trim();

  const {
    data: totalCount,
    isSuccess: isCountSuccess,
    isError: isCountError,
  } = useObjectsCount(
    {
      objectKind: params.peer,
      filters: search ? [{ name: "any__value", value: search }] : undefined,
    },
    { enabled: isEnabled }
  );

  return useInfiniteQuery({
    ...getRelationshipsInfiniteQueryOptions(
      {
        ...params,
        search,
        branchName: currentBranch.name,
        atDate: timeMachineDate,
      },
      { totalCount }
    ),
    ...config,
    enabled: (isCountSuccess || isCountError) && config?.enabled,
  });
}
