import { MenuSection } from "@infrahub/ui";
import { useIsMutating } from "@tanstack/react-query";
import { toast } from "react-toastify";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { CheckNotStartedAlert } from "@/entities/checks/ui/check-not-started-alert";
import { useCanRunCheckDefinitions } from "@/entities/checks/ui/hooks/use-can-run-check-definitions";
import { checksMutationKeys } from "@/entities/checks/ui/queries/check.query-keys";
import { useGetNodeCheckDefinitions } from "@/entities/checks/ui/queries/get-node-check-definitions.query";
import { useRunCheckDefinitionMutation } from "@/entities/checks/ui/queries/run-check-definition.mutation";
import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";
import { RunForNodeMenuItem } from "@/entities/groups/ui/run-for-node-menu-item";
import { showRunForNodeStartedAlert } from "@/entities/groups/ui/run-started-alert";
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
  const { currentBranch } = useCurrentBranch();

  // Selecting the item closes the menu and unmounts it before the request returns, so the callbacks
  // are hook options and the pending state is read from the mutation cache.
  const mutationKey = checksMutationKeys.runForNode({
    checkDefinitionId: definition.id,
    nodeId: node.id,
    branchName: currentBranch.name,
  });
  const { mutate } = useRunCheckDefinitionMutation({
    mutationKey,
    onSuccess: ({ taskId }) => {
      showRunForNodeStartedAlert(`Check ${definition.label} started for ${nodeLabel}.`, taskId);
    },
    onError: (error) => {
      toast(<CheckNotStartedAlert checkLabel={definition.label} reason={error.message} />);
    },
  });
  const isPending = useIsMutating({ mutationKey }) > 0;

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
