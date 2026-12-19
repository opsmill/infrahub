import { queryOptions, useQuery } from "@tanstack/react-query";

import { getBranchSchemaVersion } from "@/entities/schema-changes/domain/use-cases/get-branch-schema-version";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

export function getBranchSchemaVersionQueryOptions({ branchName }: { branchName: string }) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.schemaVersion({ branchName }),
    queryFn: () => getBranchSchemaVersion({ branchName }),
  });
}

/** The version of the schema of the branch, or null when no schema change is applied on it. */
export function useGetBranchSchemaVersion({ branchName }: { branchName: string }) {
  return useQuery(getBranchSchemaVersionQueryOptions({ branchName }));
}
