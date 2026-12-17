import type { ContextParams } from "@/shared/api/types";

import { getDefinitionsTargetingNodeFromApi } from "@/entities/groups/api/get-definitions-targeting-node-from-api";
import {
  getTargetGroupKindCountsFromApi,
  TARGET_GROUP_ALIAS_PREFIX,
} from "@/entities/groups/api/get-target-group-kind-counts-from-api";
import type {
  NodeTargetingDefinition,
  TargetingDefinitionKind,
} from "@/entities/groups/domain/model/node-targeting-definition";
import { selectDefinitionsTargetingNode } from "@/entities/groups/domain/rules/select-definitions-targeting-node";

export interface GetDefinitionsTargetingNodeParams extends ContextParams {
  definitionKind: TargetingDefinitionKind;
  nodeId: string;
  nodeKind: string;
}

export type GetDefinitionsTargetingNodeResult = NodeTargetingDefinition[];

export type GetDefinitionsTargetingNode = (
  params: GetDefinitionsTargetingNodeParams
) => Promise<GetDefinitionsTargetingNodeResult>;

const isCountField = (value: unknown): value is { count: number } =>
  typeof value === "object" &&
  value !== null &&
  "count" in value &&
  typeof value.count === "number";

export const getDefinitionsTargetingNode: GetDefinitionsTargetingNode = async ({
  definitionKind,
  nodeId,
  nodeKind,
  branchName,
  atDate,
}) => {
  const { data } = await getDefinitionsTargetingNodeFromApi({
    definitionKind,
    nodeId,
    branchName,
    atDate,
  });

  const definitions = data[definitionKind].edges.flatMap(({ node }) => (node ? [node] : []));
  const groupIds = [
    ...new Set(definitions.flatMap(({ targets }) => (targets.node?.id ? [targets.node.id] : []))),
  ];
  if (groupIds.length === 0) return [];

  const { data: countData } = await getTargetGroupKindCountsFromApi({
    definitionKind,
    nodeKind,
    groupIds,
    branchName,
    atDate,
  });
  const countByAlias = new Map(
    typeof countData === "object" && countData !== null ? Object.entries(countData) : []
  );
  const kindCountByGroupId = new Map(
    groupIds.map((groupId, index) => {
      const field = countByAlias.get(`${TARGET_GROUP_ALIAS_PREFIX}${index}`);
      return [groupId, isCountField(field) ? field.count : 0];
    })
  );

  return selectDefinitionsTargetingNode({ definitions, kindCountByGroupId });
};
