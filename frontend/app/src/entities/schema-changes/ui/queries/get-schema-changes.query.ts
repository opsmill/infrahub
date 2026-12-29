import { infiniteQueryOptions, useInfiniteQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import type { SchemaChangeHistoryScope } from "@/entities/schema-changes/domain/model/schema-change";
import { getSchemaChanges } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGES_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

import { getSchemaChangePollInterval } from "./schema-change-poll-interval";

interface HistoryQueryParams {
  branchName: string;
  scope: SchemaChangeHistoryScope;
}

export function getSchemaChangesQueryOptions({ branchName, scope }: HistoryQueryParams) {
  const limit = SCHEMA_CHANGES_PAGE_SIZE;

  return infiniteQueryOptions({
    queryKey:
      scope === "MERGE"
        ? schemaChangesQueryKeys.listToMerge({ branchName, limit })
        : schemaChangesQueryKeys.list({ branchName, limit }),
    queryFn: ({ pageParam }) => getSchemaChanges({ branchName, scope, limit, offset: pageParam }),
    initialPageParam: 0,
    staleTime: LIVE_QUERY_STALE_TIME_MS,
    refetchInterval:
      scope === "MERGE"
        ? false
        : ({ state }) => {
            for (const page of state.data?.pages ?? []) {
              const running = page.items.find((change) => change.status === "RUNNING");
              if (running) return getSchemaChangePollInterval(running.created_at);
            }
            return false;
          },
    getNextPageParam: (lastPage, _, lastOffset) => {
      const nextOffset = lastOffset + limit;
      return nextOffset < lastPage.count ? nextOffset : undefined;
    },
  });
}

export function useGetSchemaChanges(params: HistoryQueryParams) {
  return useInfiniteQuery(getSchemaChangesQueryOptions(params));
}

/** How many schema changes a merge of the branch applies, read with the first page of them. */
export function useGetSchemaChangeToMergeCount({ branchName }: { branchName: string }) {
  return useInfiniteQuery({
    ...getSchemaChangesQueryOptions({ branchName, scope: "MERGE" }),
    select: (data) => data.pages.at(-1)?.count ?? 0,
  });
}
