import { MenuSection } from "@infrahub/ui";
import { useIsMutating } from "@tanstack/react-query";
import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { canRunGenerators } from "@/entities/generators/domain/rules/can-run-generators";
import { generatorsMutationKeys } from "@/entities/generators/ui/queries/generator.query-keys";
import { useGetNodeGeneratorDefinitions } from "@/entities/generators/ui/queries/get-node-generator-definitions.query";
import { useRunGeneratorMutation } from "@/entities/generators/ui/queries/run-generator.mutation";
import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";
import { RunForNodeMenuItem } from "@/entities/groups/ui/run-for-node-menu-item";
import { showRunForNodeStartedAlert } from "@/entities/groups/ui/run-started-alert";
import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { EDIT_DEFAULT_BRANCH } from "@/entities/permission/domain/model/permission";
import { useHasGlobalPermission } from "@/entities/permission/ui/queries/has-global-permission.query";

export interface NodeGeneratorsMenuSectionProps {
  node: NodeCore;
}

export function NodeGeneratorsMenuSection({ node }: NodeGeneratorsMenuSectionProps) {
  const canRun = useCanRunGenerators();
  const { data: definitions = [] } = useGetNodeGeneratorDefinitions(
    { nodeId: node.id, nodeKind: node.__typename },
    { enabled: canRun }
  );

  if (!canRun || definitions.length === 0) return null;

  return (
    <MenuSection title="Generators">
      {definitions.map((definition) => (
        <RunGeneratorMenuItem key={definition.id} definition={definition} node={node} />
      ))}
    </MenuSection>
  );
}

function useCanRunGenerators() {
  const { isAuthenticated } = useAuth();
  const { currentBranch } = useCurrentBranch();
  const isDefaultBranch = !!currentBranch.is_default;
  const { data: hasEditDefaultBranch } = useHasGlobalPermission(EDIT_DEFAULT_BRANCH, {
    enabled: isAuthenticated && isDefaultBranch,
  });

  return canRunGenerators({ isAuthenticated, isDefaultBranch, hasEditDefaultBranch });
}

interface RunGeneratorMenuItemProps {
  definition: NodeTargetingDefinition;
  node: NodeCore;
}

function RunGeneratorMenuItem({ definition, node }: RunGeneratorMenuItemProps) {
  const nodeLabel = getNodeLabel(node);
  const { currentBranch } = useCurrentBranch();

  // Selecting the item closes the menu and unmounts it before the request returns, so the callbacks
  // are hook options and the pending state is read from the mutation cache.
  const mutationKey = generatorsMutationKeys.runForNode({
    generatorId: definition.id,
    nodeId: node.id,
    branchName: currentBranch.name,
  });
  const { mutate } = useRunGeneratorMutation({
    mutationKey,
    onSuccess: ({ taskId }) => {
      showRunForNodeStartedAlert(`Generator ${definition.label} started for ${nodeLabel}.`, taskId);
    },
    onError: (error) => {
      toast(<GeneratorNotStartedAlert generatorLabel={definition.label} reason={error.message} />);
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

interface GeneratorNotStartedAlertProps {
  generatorLabel: string;
  reason: string;
}

function GeneratorNotStartedAlert({ generatorLabel, reason }: GeneratorNotStartedAlertProps) {
  return (
    <Alert
      type={ALERT_TYPES.ERROR}
      message={`Could not start generator ${generatorLabel}: ${reason}`}
    />
  );
}
