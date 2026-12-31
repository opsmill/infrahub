import { queryOptions, useQuery } from "@tanstack/react-query";

import type { ContextParams } from "@/shared/api/types";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  GetObjectConvertFieldsMapping,
  type GetObjectConvertFieldsMappingParams,
} from "@/entities/nodes/convert/domain/use-cases/get-object-convert-fields-mapping";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

export function getConvertFieldsMappingOptions(params: GetObjectConvertFieldsMappingParams) {
  return queryOptions({
    queryKey: objectQueryKeys.convert(params),
    queryFn: () => GetObjectConvertFieldsMapping(params),
  });
}

export const useGetObjectConvertFieldsMapping = (
  params: Omit<GetObjectConvertFieldsMappingParams, keyof ContextParams>
) => {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();

  return useQuery(
    getConvertFieldsMappingOptions({
      ...params,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    })
  );
};
