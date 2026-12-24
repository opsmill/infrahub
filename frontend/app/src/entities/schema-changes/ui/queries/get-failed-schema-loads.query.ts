import { useInfiniteQuery } from "@tanstack/react-query";
import React from "react";

import { getFailedSchemaLoads } from "@/entities/schema-changes/domain/use-cases/get-failed-schema-loads";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGES_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export function useGetFailedSchemaLoads({
  branchName,
  enabled,
  runningId,
}: {
  branchName: string;
  enabled: boolean;
  runningId?: string;
}) {
  const limit = SCHEMA_CHANGES_PAGE_SIZE;
  const query = useInfiniteQuery({
    queryKey: schemaChangesQueryKeys.failedLoads({ branchName, limit }),
    queryFn: ({ pageParam }) => getFailedSchemaLoads({ branchName, limit, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (page, _, offset) =>
      offset + limit < page.count ? offset + limit : undefined,
    enabled,
  });

  // History can finish polling before the detail view sees the failure, or while another revision is selected.
  const previous = React.useRef({ branchName, runningId });
  const { refetch, isFetching } = query;
  React.useEffect(() => {
    const last = previous.current;
    if (
      enabled &&
      last.branchName === branchName &&
      last.runningId &&
      last.runningId !== runningId
    ) {
      // A refetch during the first read would reuse its pre-failure response.
      if (isFetching) return;
      refetch();
    }
    previous.current = { branchName, runningId };
  }, [branchName, runningId, enabled, isFetching, refetch]);

  return query;
}
