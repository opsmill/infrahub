import { queryOptions, useQuery } from "@tanstack/react-query";

import { useCurrentFormContext } from "@/shared/components/form/utils/form-context";
import { useTimeFrameDate } from "@/shared/routing/time-frame-provider";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import {
  type DefaultParentInput,
  type DefaultParentParams,
  getDefaultParent,
} from "@/entities/nodes/relationships/domain/use-cases/get-default-parent";

export function getDefaultParentQueryOptions(params: DefaultParentParams) {
  return queryOptions({
    queryKey: [
      ...objectQueryKeys.allWithContext(params),
      "default-parent",
      {
        defaultValueId: params.defaultValue?.value?.id,
        parentRelationship: params.parentRelationship,
        parentSchemaKind: params.parentSchema?.kind,
        parentId: params.parentData?.id,
      },
    ],
    queryFn: () => getDefaultParent(params),
  });
}

export function useDefaultParent(params: DefaultParentInput) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useTimeFrameDate();
  const formContext = useCurrentFormContext();

  return useQuery(
    getDefaultParentQueryOptions({
      ...params,
      parentSchema: formContext.parentSchema,
      parentData: formContext.parentData,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    })
  );
}
