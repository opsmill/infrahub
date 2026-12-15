import { queryOptions, useQuery } from "@tanstack/react-query";

import { getAllSchemaChanges } from "@/entities/schema-changes/domain/use-cases/get-all-schema-changes";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGES_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export function getAllSchemaChangesQueryOptions({ branchName }: { branchName: string }) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.allApplied({ branchName }),
    queryFn: () => getAllSchemaChanges({ branchName, pageSize: SCHEMA_CHANGES_PAGE_SIZE }),
  });
}

/** Every applied schema change of the branch, newest first, as the merge into the default branch applies them. */
export function useGetAllSchemaChanges(params: { branchName: string }) {
  return useQuery(getAllSchemaChangesQueryOptions(params));
}
