import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { canRunGenerators } from "@/entities/generators/domain/rules/can-run-generators";
import { generatorsMutationKeys } from "@/entities/generators/ui/queries/generator.query-keys";
import { useGetNodeGeneratorDefinitions } from "@/entities/generators/ui/queries/get-node-generator-definitions.query";
import { useRunGeneratorMutation } from "@/entities/generators/ui/queries/run-generator.mutation";
import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";
import {
  getRunForNodeMutationCallbacks,
  RunForNodeMenuItem,
} from "@/entities/groups/ui/run-for-node-menu-item";
import { RunForNodeMenuSection } from "@/entities/groups/ui/run-for-node-menu-section";
import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { EDIT_DEFAULT_BRANCH } from "@/entities/permission/domain/model/permission";
import { useHasGlobalPermission } from "@/entities/permission/ui/queries/has-global-permission.query";

const LOAD_FAILED_LABEL = "Could not load Generators";

export interface NodeGeneratorsMenuSectionProps {
  node: NodeCore;
}

export function NodeGeneratorsMenuSection({ node }: NodeGeneratorsMenuSectionProps) {
  const canRun = useCanRunGenerators();
  const { data: definitions, isError } = useGetNodeGeneratorDefinitions(
    { nodeId: node.id, nodeKind: node.__typename },
    { enabled: canRun }
  );

  return (
    <RunForNodeMenuSection
      title="Generators"
      isAllowed={canRun}
      definitions={definitions}
      isLoadFailed={isError}
      loadFailedLabel={LOAD_FAILED_LABEL}
      renderItem={(definition) => <RunGeneratorMenuItem definition={definition} node={node} />}
    />
  );
}

// A failed permission request reads as allowed, so the backend decides and its refusal is shown.
function useCanRunGenerators() {
  const { isAuthenticated } = useAuth();
  const { currentBranch } = useCurrentBranch();
  const isDefaultBranch = !!currentBranch.is_default;
  const editDefaultBranchQuery = useHasGlobalPermission(EDIT_DEFAULT_BRANCH, {
    enabled: isAuthenticated && isDefaultBranch,
  });

  return canRunGenerators({
    isAuthenticated,
    isDefaultBranch,
    hasEditDefaultBranch:
      editDefaultBranchQuery.data ?? (editDefaultBranchQuery.isError || undefined),
  });
}

interface RunGeneratorMenuItemProps {
  definition: NodeTargetingDefinition;
  node: NodeCore;
}

function RunGeneratorMenuItem({ definition, node }: RunGeneratorMenuItemProps) {
  const nodeLabel = getNodeLabel(node);
  const { currentBranch } = useCurrentBranch();
  const mutationKey = generatorsMutationKeys.runForNode({
    generatorId: definition.id,
    nodeId: node.id,
    branchName: currentBranch.name,
  });
  const { mutate } = useRunGeneratorMutation({
    mutationKey,
    ...getRunForNodeMutationCallbacks({
      startedMessage: `Generator ${definition.label} started for ${nodeLabel}.`,
      runLabel: `generator ${definition.label}`,
    }),
  });

  return (
    <RunForNodeMenuItem
      definition={definition}
      nodeLabel={nodeLabel}
      mutationKey={mutationKey}
      onRun={() =>
        mutate({
          generatorId: definition.id,
          targetNodeIds: [node.id],
          processErrorMessage: () => {},
        })
      }
    />
  );
}
