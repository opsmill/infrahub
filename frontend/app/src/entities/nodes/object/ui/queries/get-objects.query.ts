import { useInfiniteQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams, InfiniteQueryConfig, PaginationParams } from "@/shared/api/types";
import {
  infiniteQueryOptionsWithOptimizedPageSize,
  type OptimizedPageSizeConfig,
} from "@/shared/libs/react-query/infinite-query-options-with-optimized-page-size";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getObjectListFields } from "@/entities/nodes/object/domain/rules/get-object-list-fields";
import {
  type GetObjectsParams,
  getObjects,
} from "@/entities/nodes/object/domain/use-cases/get-objects";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { getNames, objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

type GetObjectsQueryParams = Omit<GetObjectsParams, keyof PaginationParams>;

export function getObjectsInfiniteQueryOptions(
  params: GetObjectsQueryParams,
  config?: OptimizedPageSizeConfig
) {
  const { attributes, relationships } = getObjectListFields(params);

  return infiniteQueryOptionsWithOptimizedPageSize(
    {
      queryKey: objectQueryKeys.list({
        ...params,
        objectKind: params.schema.kind!,
        request: {
          attributes: getNames(attributes),
          relationships: getNames(relationships),
          options: [params.attributesOptions, params.relationshipsOptions],
        },
      }),
      queryFn: ({ pageParam }) =>
        getObjects({
          ...params,
          offset: pageParam.offset,
          limit: pageParam.limit,
        }),
    },
    config
  );
}

export function useObjects(
  params: Omit<GetObjectsQueryParams, keyof ContextParams>,
  config?: InfiniteQueryConfig<typeof getObjectsInfiniteQueryOptions>
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  const {
    data: totalCount,
    isSuccess: isCountSuccess,
    isError: isCountError,
  } = useObjectsCount(
    {
      objectKind: params.schema.kind!,
      filters: params.filters,
    },
    // The list and its count must be equally recent.
    typeof config?.staleTime === "number" ? { staleTime: config.staleTime } : undefined
  );

  return useInfiniteQuery({
    ...getObjectsInfiniteQueryOptions(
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
