import { infiniteQueryOptions, useInfiniteQuery } from "@tanstack/react-query";

import { getSchemaChanges } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGES_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export interface SchemaChangesQueryParams {
  branchName: string;
  /** Whether the history holds the staged schema change of the branch. Default true. */
  includeStaged?: boolean;
}

export function getSchemaChangesQueryOptions({
  branchName,
  includeStaged = true,
}: SchemaChangesQueryParams) {
  const limit = SCHEMA_CHANGES_PAGE_SIZE;

  return infiniteQueryOptions({
    queryKey: schemaChangesQueryKeys.list({ branchName, limit, includeStaged }),
    queryFn: ({ pageParam }) =>
      getSchemaChanges({ branchName, limit, offset: pageParam, includeStaged }),
    initialPageParam: 0,
    getNextPageParam: (lastPage, _, lastOffset) => {
      const nextOffset = lastOffset + limit;
      return nextOffset < lastPage.count ? nextOffset : undefined;
    },
  });
}

export function useGetSchemaChanges(params: SchemaChangesQueryParams) {
  return useInfiniteQuery(getSchemaChangesQueryOptions(params));
}

/** How many schema changes the history of the branch holds, read with its first page. */
export function useGetSchemaChangeCount(params: SchemaChangesQueryParams) {
  return useInfiniteQuery({
    ...getSchemaChangesQueryOptions(params),
    select: (data) => data.pages.at(-1)?.count ?? 0,
  });
}
