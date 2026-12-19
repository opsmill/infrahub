import { infiniteQueryOptions, useInfiniteQuery } from "@tanstack/react-query";

import { getSchemaChanges } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGES_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

import { getSchemaChangePollInterval } from "./schema-change-poll-interval";

export function getSchemaChangesQueryOptions({ branchName }: { branchName: string }) {
  const limit = SCHEMA_CHANGES_PAGE_SIZE;

  return infiniteQueryOptions({
    queryKey: schemaChangesQueryKeys.list({ branchName, limit }),
    queryFn: ({ pageParam }) => getSchemaChanges({ branchName, limit, offset: pageParam }),
    initialPageParam: 0,
    refetchInterval: ({ state }) => {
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

/** The history of the branch: its staged schema change first, then the others newest first. */
export function useGetSchemaChanges({ branchName }: { branchName: string }) {
  return useInfiniteQuery(getSchemaChangesQueryOptions({ branchName }));
}
