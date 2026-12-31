import { queryOptions, useQuery } from "@tanstack/react-query";

import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import { getProfileSchemas } from "@/entities/nodes/profiles/domain/rules/get-profile-schemas";
import {
  type GetProfilesParams,
  getProfiles,
} from "@/entities/nodes/profiles/domain/use-cases/get-profiles";

export function getProfilesQueryOptions(params: GetProfilesParams) {
  return queryOptions({
    queryKey: objectQueryKeys.profiles({
      ...params,
      objectKind: params.schema.kind!,
      profileSchemas: getProfileSchemas(params.schema),
    }),
    queryFn: () => getProfiles(params),
  });
}

export const useGetProfiles = (
  params: Omit<GetProfilesParams, keyof ContextParams>,
  config?: QueryConfig<typeof getProfilesQueryOptions>
) => {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  return useQuery({
    ...getProfilesQueryOptions({
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      ...params,
    }),
    ...config,
  });
};
