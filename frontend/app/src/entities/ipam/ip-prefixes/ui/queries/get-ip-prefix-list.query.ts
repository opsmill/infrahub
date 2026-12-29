import { useInfiniteQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import type { ContextParams, InfiniteQueryConfig, PaginationParams } from "@/shared/api/types";
import {
  infiniteQueryOptionsWithOptimizedPageSize,
  type OptimizedPageSizeConfig,
} from "@/shared/libs/react-query/infinite-query-options-with-optimized-page-size";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { shouldExcludeIpAvailability } from "@/entities/ipam/ip-availability/domain/rules/should-exclude-ip-availability";
import { IP_PREFIX_GENERIC } from "@/entities/ipam/ip-prefixes/domain/model/ip-prefix";
import { getPrefixAttributesVisibleInListView } from "@/entities/ipam/ip-prefixes/domain/rules/get-prefix-attributes-visible-in-list-view";
import {
  type GetIpPrefixListParams,
  getIpPrefixList,
} from "@/entities/ipam/ip-prefixes/domain/use-cases/get-ip-prefix-list";
import { getRelationshipsVisibleInListView } from "@/entities/nodes/object/domain/rules/get-relationships-visible-in-list-view";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { getNames, objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

type GetIpPrefixListInfiniteQueryParams = Omit<GetIpPrefixListParams, keyof PaginationParams>;

export function getIpPrefixListInfiniteQueryOptions(
  params: GetIpPrefixListInfiniteQueryParams,
  config?: OptimizedPageSizeConfig
) {
  return infiniteQueryOptionsWithOptimizedPageSize(
    {
      queryKey: objectQueryKeys.list({
        ...params,
        objectKind: params.schema.kind!,
        request: {
          name: "ip-prefixes",
          attributes: getNames(
            getPrefixAttributesVisibleInListView(params.schema.attributes ?? [])
          ),
          relationships: getNames(
            getRelationshipsVisibleInListView(params.schema.relationships ?? [])
          ),
        },
      }),
      queryFn: ({ pageParam }) =>
        getIpPrefixList({
          ...params,
          offset: pageParam.offset,
          limit: pageParam.limit,
        }),
      // The available rows start a create form, so they must not offer what another user has just taken.
      staleTime: LIVE_QUERY_STALE_TIME_MS,
    },
    config
  );
}

export function useGetIpPrefixList(
  params: Omit<GetIpPrefixListInfiniteQueryParams, keyof ContextParams>,
  config?: InfiniteQueryConfig<typeof getIpPrefixListInfiniteQueryOptions>
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  const {
    data: totalCount,
    isSuccess: isCountSuccess,
    isError: isCountError,
  } = useObjectsCount({
    objectKind: shouldExcludeIpAvailability(params.filters ?? [], params.sort)
      ? params.schema.kind!
      : IP_PREFIX_GENERIC,
    filters: params.filters,
  });

  return useInfiniteQuery({
    ...getIpPrefixListInfiniteQueryOptions(
      {
        ...params,
        branchName: currentBranch.name,
        atDate: timeMachineDate,
      },
      { totalCount }
    ),
    ...config,
    enabled: (isCountSuccess || isCountError) && config?.enabled,
  });
}
