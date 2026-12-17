import type { ContextParams } from "@/shared/api/types";

import {
  getTargetGroupKindCountsFromApi,
  TARGET_GROUP_ALIAS_PREFIX,
} from "@/entities/groups/api/get-target-group-kind-counts-from-api";
import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";
import {
  type DefinitionTargetData,
  selectDefinitionsTargetingNode,
} from "@/entities/groups/domain/rules/select-definitions-targeting-node";

export interface FilterDefinitionsTargetingNodeParams extends ContextParams {
  definitions: DefinitionTargetData[];
  definitionKind: string;
  nodeKind: string;
}

export type FilterDefinitionsTargetingNode = (
  params: FilterDefinitionsTargetingNodeParams
) => Promise<NodeTargetingDefinition[]>;

const isCountField = (value: unknown): value is { count: number } =>
  typeof value === "object" &&
  value !== null &&
  "count" in value &&
  typeof value.count === "number";

export const filterDefinitionsTargetingNode: FilterDefinitionsTargetingNode = async ({
  definitions,
  definitionKind,
  nodeKind,
  branchName,
  atDate,
}) => {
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
