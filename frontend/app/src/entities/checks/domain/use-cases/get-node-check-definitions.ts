import type { ContextParams } from "@/shared/api/types";

import { getCheckDefinitionsTargetingNodeFromApi } from "@/entities/checks/api/get-check-definitions-targeting-node-from-api";
import { CHECK_DEFINITION_KIND } from "@/entities/checks/domain/model/check-definition";
import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";
import { filterDefinitionsTargetingNode } from "@/entities/groups/domain/use-cases/filter-definitions-targeting-node";

export interface GetNodeCheckDefinitionsParams extends ContextParams {
  nodeId: string;
  nodeKind: string;
}

export type GetNodeCheckDefinitionsResult = NodeTargetingDefinition[];

export type GetNodeCheckDefinitions = (
  params: GetNodeCheckDefinitionsParams
) => Promise<GetNodeCheckDefinitionsResult>;

export const getNodeCheckDefinitions: GetNodeCheckDefinitions = async ({
  nodeId,
  nodeKind,
  branchName,
  atDate,
}) => {
  const { edges } = await getCheckDefinitionsTargetingNodeFromApi({ nodeId, branchName, atDate });

  return filterDefinitionsTargetingNode({
    definitions: edges.flatMap(({ node }) => (node ? [node] : [])),
    definitionKind: CHECK_DEFINITION_KIND,
    nodeKind,
    branchName,
    atDate,
  });
};
