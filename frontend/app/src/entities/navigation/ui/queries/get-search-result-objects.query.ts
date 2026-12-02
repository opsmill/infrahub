import { queryOptions, skipToken, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetSearchResultObjectsParams,
  getSearchResultObjects,
} from "@/entities/navigation/domain/use-cases/get-search-result-objects";
import type { ObjectResult } from "@/entities/navigation/domain/use-cases/search-anywhere";
import { searchAnywhereQueryKeys } from "@/entities/navigation/ui/queries/search-anywhere.query-keys";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface GetSearchResultObjectsQueryParams
  extends Omit<GetSearchResultObjectsParams, "objectSchema"> {
  objectSchema: ModelSchema | null;
}

export function getSearchResultObjectsQueryOptions({
  objectSchema,
  ...params
}: GetSearchResultObjectsQueryParams) {
  return queryOptions({
    queryKey: searchAnywhereQueryKeys.resultObjects(params),
    queryFn: objectSchema ? () => getSearchResultObjects({ ...params, objectSchema }) : skipToken,
    // The user comes back to this tab after opening a result in a new one, and every loaded batch would refetch.
    refetchOnWindowFocus: false,
  });
}

export function useGetSearchResultObject(node: ObjectResult, batchIds: string[]) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);
  const { schema } = useSchema(node.kind);

  const {
    data: object,
    isPending,
    error,
  } = useQuery({
    ...getSearchResultObjectsQueryOptions({
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      objectKind: node.kind,
      objectSchema: schema,
      objectIds: batchIds,
    }),
    select: (objects) => objects.find(({ id }) => id === node.id),
  });

  return { schema, object, isPending, error };
}
