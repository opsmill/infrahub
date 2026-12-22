import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";
import { use } from "react";

import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type GetObjectForEditingParams,
  getObjectForEditing,
} from "@/entities/nodes/object/domain/use-cases/get-object-for-editing";
import { objectItemEditQueryKeys } from "@/entities/nodes/object/ui/queries/object-item-edit.query-keys";
import { isTemplateSchema } from "@/entities/schema/domain/rules/is-template-schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import { SchemaReadyContext } from "@/entities/schema/ui/providers/schema-provider";

export function getObjectForEditingQueryOptions(params: GetObjectForEditingParams) {
  const { objectKind, objectId, extraRelationshipNames, branchName, atDate } = params;

  return queryOptions({
    queryKey: objectItemEditQueryKeys.detail({
      objectKind,
      objectId,
      extraRelationshipNames,
      branchName,
      atDate,
    }),
    queryFn: () => getObjectForEditing(params),
  });
}

export type UseGetObjectForEditingOptions = QueryConfig<typeof getObjectForEditingQueryOptions>;

export function useGetObjectForEditing(
  params: Omit<GetObjectForEditingParams, keyof ContextParams>,
  config?: UseGetObjectForEditingOptions
) {
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  const ready = use(SchemaReadyContext);
  const template = isTemplateSchema(params.schema);
  const { schema: target } = useSchema(template ? params.schema.name : undefined);
  return useQuery({
    ...getObjectForEditingQueryOptions({
      ...params,
      templateTarget: template ? target : undefined,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
    }),
    ...config,
    enabled: ready ? (config?.enabled ?? true) : false,
  });
}
