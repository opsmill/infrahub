import type { ContextParams } from "@/shared/api/types";

import type { GetDefinitionsTargetingNodeParams } from "@/entities/groups/domain/use-cases/get-definitions-targeting-node";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

export const checksQueryKeys = {
  all: (context: ContextParams) => [...objectQueryKeys.allWithContext(context), "checks"] as const,
  nodeDefinitions: ({
    branchName,
    atDate,
    nodeKind,
    nodeId,
  }: Omit<GetDefinitionsTargetingNodeParams, "definitionKind">) =>
    [...checksQueryKeys.all({ branchName, atDate }), "node-definitions", nodeKind, nodeId] as const,
} as const;
