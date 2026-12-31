import { useInfiniteQuery } from "@tanstack/react-query";

import type { ContextParams, InfiniteQueryConfig, PaginationParams } from "@/shared/api/types";
import {
  infiniteQueryOptionsWithOptimizedPageSize,
  type OptimizedPageSizeConfig,
} from "@/shared/libs/react-query/infinite-query-options-with-optimized-page-size";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getObjectListFields } from "@/entities/nodes/object/domain/rules/get-object-list-fields";
import { getObjectListStaleTime } from "@/entities/nodes/object/ui/queries/get-object-list-stale-time";
import { getNames } from "@/entities/nodes/object/ui/queries/object.query-keys";
import {
  type GetObjectRelationshipsParams,
  getObjectRelationships,
} from "@/entities/nodes/relationships/domain/use-cases/get-object-relationships";
import { useGetRelationshipCount } from "@/entities/nodes/relationships/ui/queries/get-relationship-count.query";
import { relationshipsQueryKeys } from "@/entities/nodes/relationships/ui/queries/relationships.query-keys";

export type GetObjectRelationshipsQueryOptionsParams = Omit<
  GetObjectRelationshipsParams,
  keyof PaginationParams
>;

export function getObjectRelationshipsQueryOptions(
  params: GetObjectRelationshipsQueryOptionsParams,
  config?: OptimizedPageSizeConfig
) {
  const { attributes, relationships } = getObjectListFields({ schema: params.relationshipSchema });

  return infiniteQueryOptionsWithOptimizedPageSize(
    {
      queryKey: relationshipsQueryKeys.list({
        ...params,
        objectKind: params.parentKind,
        objectId: params.parentId,
        request: {
          kind: params.relationshipSchema.kind,
          attributes: getNames(attributes),
          relationships: getNames(relationships),
        },
      }),
      queryFn: ({ pageParam }) =>
        getObjectRelationships({
          ...params,
          offset: pageParam.offset,
          limit: pageParam.limit,
        }),
      staleTime: getObjectListStaleTime(params.relationshipSchema),
    },
    config
  );
}

export type UseObjectRelationshipsParams = Omit<
  GetObjectRelationshipsQueryOptionsParams,
  keyof ContextParams
>;

export function useObjectRelationships(
  params: UseObjectRelationshipsParams,
  config?: InfiniteQueryConfig<typeof getObjectRelationshipsQueryOptions>
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  const {
    data: totalCount,
    isSuccess: isCountSuccess,
    isError: isCountError,
  } = useGetRelationshipCount({
    objectKind: params.parentKind,
    objectId: params.parentId,
    relationshipName: params.relationshipName,
  });

  return useInfiniteQuery({
    ...getObjectRelationshipsQueryOptions(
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
