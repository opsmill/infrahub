import type { ContextParams } from "@/shared/api/types";

import { getGeneratorDefinitionsForNodeFromApi } from "@/entities/generators/api/get-generator-definitions-for-node-from-api";
import { GENERATOR_DEFINITION_KIND } from "@/entities/generators/domain/model/generator";
import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";
import { filterDefinitionsTargetingNode } from "@/entities/groups/domain/use-cases/filter-definitions-targeting-node";

export interface GetNodeGeneratorDefinitionsParams extends ContextParams {
  nodeId: string;
  nodeKind: string;
}

export type GetNodeGeneratorDefinitionsResult = NodeTargetingDefinition[];

export type GetNodeGeneratorDefinitions = (
  params: GetNodeGeneratorDefinitionsParams
) => Promise<GetNodeGeneratorDefinitionsResult>;

export const getNodeGeneratorDefinitions: GetNodeGeneratorDefinitions = async ({
  nodeId,
  nodeKind,
  branchName,
  atDate,
}) => {
  const { edges } = await getGeneratorDefinitionsForNodeFromApi({ nodeId, branchName, atDate });

  return filterDefinitionsTargetingNode({
    definitions: edges.flatMap(({ node }) => (node ? [node] : [])),
    definitionKind: GENERATOR_DEFINITION_KIND,
    nodeKind,
    branchName,
    atDate,
  });
};
