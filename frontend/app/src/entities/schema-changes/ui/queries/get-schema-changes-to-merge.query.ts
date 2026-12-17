import { infiniteQueryOptions, useInfiniteQuery } from "@tanstack/react-query";

import { getSchemaChangesToMerge } from "@/entities/schema-changes/domain/use-cases/get-schema-changes-to-merge";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGES_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export function getSchemaChangesToMergeQueryOptions({ branchName }: { branchName: string }) {
  const limit = SCHEMA_CHANGES_PAGE_SIZE;

  return infiniteQueryOptions({
    queryKey: schemaChangesQueryKeys.listToMerge({ branchName, limit }),
    queryFn: ({ pageParam }) => getSchemaChangesToMerge({ branchName, limit, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (lastPage, _, lastOffset) => {
      const nextOffset = lastOffset + limit;
      return nextOffset < lastPage.count ? nextOffset : undefined;
    },
  });
}

/** The schema changes of the branch that its merge applies to the default branch, the newest first. */
export function useGetSchemaChangesToMerge({ branchName }: { branchName: string }) {
  return useInfiniteQuery(getSchemaChangesToMergeQueryOptions({ branchName }));
}

/** How many schema changes a merge of the branch applies, read with the first page of them. */
export function useGetSchemaChangeToMergeCount({ branchName }: { branchName: string }) {
  return useInfiniteQuery({
    ...getSchemaChangesToMergeQueryOptions({ branchName }),
    select: (data) => data.pages.at(-1)?.count ?? 0,
  });
}
