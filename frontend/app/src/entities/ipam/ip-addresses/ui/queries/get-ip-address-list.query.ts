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
import { IP_ADDRESS_GENERIC } from "@/entities/ipam/ip-addresses/domain/model/ip-address";
import { getIpAddressAttributesVisibleInListView } from "@/entities/ipam/ip-addresses/domain/rules/get-ip-address-attributes-visible-in-list-view";
import { getIpAddressRelationshipsVisibleInListView } from "@/entities/ipam/ip-addresses/domain/rules/get-ip-address-relationships-visible-in-list-view";
import {
  type GetIpAddressListParams,
  getIpAddressList,
} from "@/entities/ipam/ip-addresses/domain/use-cases/get-ip-address-list";
import { shouldExcludeIpAvailability } from "@/entities/ipam/ip-availability/domain/rules/should-exclude-ip-availability";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { getNames, objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

type GetIpAddressListInfiniteQueryParams = Omit<GetIpAddressListParams, keyof PaginationParams>;

export function getIpAddressListInfiniteQueryOptions(
  params: GetIpAddressListInfiniteQueryParams,
  config?: OptimizedPageSizeConfig
) {
  return infiniteQueryOptionsWithOptimizedPageSize(
    {
      queryKey: objectQueryKeys.list({
        ...params,
        objectKind: params.schema.kind!,
        request: {
          name: "ip-addresses",
          attributes: getNames(
            getIpAddressAttributesVisibleInListView(params.schema.attributes ?? [])
          ),
          relationships: getNames(
            getIpAddressRelationshipsVisibleInListView(params.schema.relationships ?? [])
          ),
        },
      }),
      queryFn: ({ pageParam }) =>
        getIpAddressList({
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

export function useGetIpAddressList(
  params: Omit<GetIpAddressListInfiniteQueryParams, keyof ContextParams>,
  config?: InfiniteQueryConfig<typeof getIpAddressListInfiniteQueryOptions>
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
      : IP_ADDRESS_GENERIC,
    filters: params.filters,
  });

  return useInfiniteQuery({
    ...getIpAddressListInfiniteQueryOptions(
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
