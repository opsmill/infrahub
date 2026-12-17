import type { ContextParams } from "@/shared/api/types";

import type { GetNodeGeneratorDefinitionsParams } from "@/entities/generators/domain/use-cases/get-node-generator-definitions";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";

export const generatorsQueryKeys = {
  all: (context: ContextParams) =>
    [...objectQueryKeys.allWithContext(context), "generators"] as const,
  nodeDefinitions: ({ branchName, atDate, ...params }: GetNodeGeneratorDefinitionsParams) =>
    [...generatorsQueryKeys.all({ branchName, atDate }), "node-definitions", params] as const,
} as const;

export const generatorsMutationKeys = {
  run: ["generators", "run"] as const,
  runForNode: (params: { generatorId: string; nodeId: string; branchName: string }) =>
    [...generatorsMutationKeys.run, params] as const,
} as const;
