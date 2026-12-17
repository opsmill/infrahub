import type { ButtonProps } from "@infrahub/ui";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useRunGeneratorMutation } from "@/entities/generators/ui/queries/run-generator.mutation";
import { useShowDefinitionRunStartedAlert } from "@/entities/groups/ui/definition-run-started-alert";
import {
  TargetGroupRunButton,
  type TargetGroupRunButtonCopy,
} from "@/entities/groups/ui/target-group-run-button";

const GENERATOR_RUN_COPY: TargetGroupRunButtonCopy = {
  optionsLabel: "Run generator options",
  allTargetsDescription: "Generate for all members in the target group",
  selectedTargetsDescription: "Choose specific members of target group",
  submitLabel: "Run Generator",
};

export interface RunGeneratorActionProps {
  generatorId: string;
  groupId: string;
  size?: ButtonProps["size"];
  variant?: ButtonProps["variant"];
}

export function GeneratorDefinitionRunButton({
  generatorId,
  groupId,
  size,
  variant,
}: RunGeneratorActionProps) {
  const { isPending, mutate } = useRunGeneratorMutation();
  const { isAuthenticated } = useAuth();
  const showRunStartedAlert = useShowDefinitionRunStartedAlert();

  const handleRunGenerator = (targetNodeIds?: string[]) => {
    mutate(
      { generatorId, targetNodeIds },
      {
        onSuccess: ({ taskId }) => {
          showRunStartedAlert("Generator started successfully.", taskId);
        },
      }
    );
  };

  return (
    <TargetGroupRunButton
      groupId={groupId}
      copy={GENERATOR_RUN_COPY}
      isPending={isPending}
      isDisabled={!isAuthenticated}
      onRun={handleRunGenerator}
      size={size}
      variant={variant}
    />
  );
}
