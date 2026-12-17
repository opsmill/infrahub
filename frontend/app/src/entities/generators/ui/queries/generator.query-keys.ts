import type { ContextParams } from "@/shared/api/types";

import type { GetDefinitionsTargetingNodeParams } from "@/entities/groups/domain/use-cases/get-definitions-targeting-node";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

export const generatorsQueryKeys = {
  all: (context: ContextParams) =>
    [...objectQueryKeys.allWithContext(context), "generators"] as const,
  nodeDefinitions: ({
    branchName,
    atDate,
    nodeKind,
    nodeId,
  }: Omit<GetDefinitionsTargetingNodeParams, "definitionKind">) =>
    [
      ...generatorsQueryKeys.all({ branchName, atDate }),
      "node-definitions",
      nodeKind,
      nodeId,
    ] as const,
} as const;
