import type { ContextParams } from "@/shared/api/types";

import type { GetNodeCheckDefinitionsParams } from "@/entities/checks/domain/use-cases/get-node-check-definitions";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

export const checksQueryKeys = {
  all: (context: ContextParams) => [...objectQueryKeys.allWithContext(context), "checks"] as const,
  nodeDefinitions: ({ branchName, atDate, ...params }: GetNodeCheckDefinitionsParams) =>
    [...checksQueryKeys.all({ branchName, atDate }), "node-definitions", params] as const,
} as const;

export const checksMutationKeys = {
  run: ["checks", "run"] as const,
  runForNode: (params: { checkDefinitionId: string; nodeId: string; branchName: string }) =>
    [...checksMutationKeys.run, params] as const,
} as const;
