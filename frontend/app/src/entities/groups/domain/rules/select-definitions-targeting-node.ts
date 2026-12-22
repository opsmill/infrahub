import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";

export interface DefinitionTargetData {
  __typename?: string;
  id: string;
  display_label?: string | null;
  targets: {
    node?: {
      id?: string | null;
      display_label?: string | null;
      members: { count: number };
    } | null;
  };
}

export interface SelectDefinitionsTargetingNodeParams {
  definitions: DefinitionTargetData[];
  kindCountByGroupId: Map<string, number>;
}

// A definition targets the node's kind when its target group already holds a node of that kind,
// because a definition does not declare the kind it targets.
export const selectDefinitionsTargetingNode = ({
  definitions,
  kindCountByGroupId,
}: SelectDefinitionsTargetingNodeParams): NodeTargetingDefinition[] => {
  return definitions.flatMap((definition) => {
    const group = definition.targets.node;
    if (!group?.id) return [];

    const kindCount = kindCountByGroupId.get(group.id) ?? 0;
    if (kindCount === 0) return [];

    return [
      {
        id: definition.id,
        kind: definition.__typename,
        label: definition.display_label ?? definition.id,
        groupId: group.id,
        groupLabel: group.display_label ?? group.id,
        isMember: group.members.count > 0,
      },
    ];
  });
};
