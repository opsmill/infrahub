import { MenuSection } from "@infrahub/ui";
import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { useCanRunCheckDefinitions } from "@/entities/checks/ui/hooks/use-can-run-check-definitions";
import { useGetNodeCheckDefinitions } from "@/entities/checks/ui/queries/get-node-check-definitions.query";
import { useRunCheckDefinitionMutation } from "@/entities/checks/ui/queries/run-check-definition.mutation";
import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";
import { RunForNodeMenuItem } from "@/entities/groups/ui/run-for-node-menu-item";
import { RunForNodeStartedAlert } from "@/entities/groups/ui/run-for-node-started-alert";
import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";

export interface NodeChecksMenuSectionProps {
  node: NodeCore;
}

export function NodeChecksMenuSection({ node }: NodeChecksMenuSectionProps) {
  const { isAllowed: canRun } = useCanRunCheckDefinitions();
  const { data: definitions = [] } = useGetNodeCheckDefinitions(
    { nodeId: node.id, nodeKind: node.__typename },
    { enabled: canRun }
  );

  if (!canRun || definitions.length === 0) return null;

  return (
    <MenuSection title="Checks">
      {definitions.map((definition) => (
        <RunCheckMenuItem key={definition.id} definition={definition} node={node} />
      ))}
    </MenuSection>
  );
}

interface RunCheckMenuItemProps {
  definition: NodeTargetingDefinition;
  node: NodeCore;
}

function RunCheckMenuItem({ definition, node }: RunCheckMenuItemProps) {
  const nodeLabel = getNodeLabel(node);

  // Callbacks are hook options, not `mutate` options, because selecting the item closes the menu
  // and unmounts it before the request returns.
  const { mutate, isPending } = useRunCheckDefinitionMutation({
    onSuccess: ({ taskId }) => {
      toast(
        <RunForNodeStartedAlert
          message={`Check ${definition.label} started for ${nodeLabel}.`}
          taskId={taskId}
        />
      );
    },
    onError: (error) => {
      toast(
        <Alert
          type={ALERT_TYPES.ERROR}
          message={`Could not start check ${definition.label}: ${error.message}`}
        />
      );
    },
  });

  return (
    <RunForNodeMenuItem
      id={definition.id}
      definitionLabel={definition.label}
      nodeLabel={nodeLabel}
      groupLabel={definition.groupLabel}
      isMember={definition.isMember}
      isPending={isPending}
      onRun={() => mutate({ checkDefinitionId: definition.id, targetNodeIds: [node.id] })}
    />
  );
}
