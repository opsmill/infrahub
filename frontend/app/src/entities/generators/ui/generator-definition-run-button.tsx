import type { ButtonProps } from "@infrahub/ui";

import { useShowDefinitionRunStartedAlert } from "@/entities/definition-runs/ui/run-started-alert";
import { useCanRunGenerators } from "@/entities/generators/ui/hooks/use-can-run-generators";
import { useRunGeneratorMutation } from "@/entities/generators/ui/queries/run-generator.mutation";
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
  const { isAllowed: canRun, message } = useCanRunGenerators();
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
      isDisabled={!canRun}
      disabledReason={message}
      onRun={handleRunGenerator}
      size={size}
      variant={variant}
    />
  );
}
