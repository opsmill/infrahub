import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  CheckRunStartedMessage,
  useCheckInstancesUrl,
} from "@/entities/checks/ui/check-run-started-message";
import { useCanRunCheckDefinitions } from "@/entities/checks/ui/hooks/use-can-run-check-definitions";
import { checksMutationKeys } from "@/entities/checks/ui/queries/check.query-keys";
import { useGetNodeCheckDefinitions } from "@/entities/checks/ui/queries/get-node-check-definitions.query";
import { useRunCheckDefinitionMutation } from "@/entities/checks/ui/queries/run-check-definition.mutation";
import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";
import {
  RunForNodeMenuItem,
  useRunForNodeMutationCallbacks,
} from "@/entities/groups/ui/run-for-node-menu-item";
import { RunForNodeMenuSection } from "@/entities/groups/ui/run-for-node-menu-section";
import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";

const LOAD_FAILED_LABEL = "Could not load checks";

export interface NodeChecksMenuSectionProps {
  node: NodeCore;
}

export function NodeChecksMenuSection({ node }: NodeChecksMenuSectionProps) {
  const { isAllowed } = useCanRunCheckDefinitions();
  const { data: definitions, isError } = useGetNodeCheckDefinitions(
    { nodeId: node.id, nodeKind: node.__typename },
    { enabled: isAllowed }
  );

  return (
    <RunForNodeMenuSection
      title="Checks"
      isAllowed={isAllowed}
      definitions={definitions}
      isLoadFailed={isError}
      loadFailedLabel={LOAD_FAILED_LABEL}
      renderItem={(definition) => <RunCheckMenuItem definition={definition} node={node} />}
    />
  );
}

interface RunCheckMenuItemProps {
  definition: NodeTargetingDefinition;
  node: NodeCore;
}

function RunCheckMenuItem({ definition, node }: RunCheckMenuItemProps) {
  const checkInstancesUrl = useCheckInstancesUrl();

  const nodeLabel = getNodeLabel(node);
  const { currentBranch } = useCurrentBranch();
  const mutationKey = checksMutationKeys.runForNode({
    checkDefinitionId: definition.id,
    nodeId: node.id,
    branchName: currentBranch.name,
  });
  const { mutate } = useRunCheckDefinitionMutation({
    mutationKey,
    ...useRunForNodeMutationCallbacks({
      startedMessage: (
        <CheckRunStartedMessage
          url={checkInstancesUrl(definition.id, currentBranch.name, definition.kind)}
        >
          {`Check ${definition.label} started for ${nodeLabel}.`}
        </CheckRunStartedMessage>
      ),
      runLabel: `check ${definition.label}`,
    }),
  });

  return (
    <RunForNodeMenuItem
      definition={definition}
      nodeLabel={nodeLabel}
      mutationKey={mutationKey}
      onRun={() => mutate({ checkDefinitionId: definition.id, targetNodeIds: [node.id] })}
    />
  );
}
