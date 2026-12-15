import { infiniteQueryOptions, useInfiniteQuery } from "@tanstack/react-query";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getSchemaChanges } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGES_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export function getSchemaChangesQueryOptions({ branchName }: { branchName: string }) {
  const limit = SCHEMA_CHANGES_PAGE_SIZE;

  return infiniteQueryOptions({
    queryKey: schemaChangesQueryKeys.list({ branchName, limit }),
    queryFn: ({ pageParam }) => getSchemaChanges({ branchName, limit, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (lastPage, _, lastOffset) => {
      const nextOffset = lastOffset + limit;
      return nextOffset < lastPage.count ? nextOffset : undefined;
    },
  });
}

export function useGetSchemaChanges() {
  const { currentBranch } = useCurrentBranch();

  return useInfiniteQuery(getSchemaChangesQueryOptions({ branchName: currentBranch.name }));
}
