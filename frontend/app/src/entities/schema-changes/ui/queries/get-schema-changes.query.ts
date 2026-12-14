import { queryOptions, useQuery } from "@tanstack/react-query";

import { keepPreviousDataWithin } from "@/shared/api/keep-previous-data-within";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getSchemaChanges } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";
import {
  type SchemaChangeListKeyParams,
  schemaChangesQueryKeys,
} from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

export function getSchemaChangesQueryOptions(params: SchemaChangeListKeyParams) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.list(params),
    queryFn: () => getSchemaChanges(params),
    placeholderData: keepPreviousDataWithin(
      schemaChangesQueryKeys.lists({ branchName: params.branchName })
    ),
  });
}

export function useGetSchemaChanges(params: Omit<SchemaChangeListKeyParams, "branchName">) {
  const { currentBranch } = useCurrentBranch();

  return useQuery(getSchemaChangesQueryOptions({ ...params, branchName: currentBranch.name }));
}
