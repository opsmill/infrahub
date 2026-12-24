import { Button, type ButtonProps } from "@infrahub/ui";
import type React from "react";

import { RunButtonLabel } from "@/entities/definition-runs/ui/run-button-label";
import { useShowDefinitionRunStartedAlert } from "@/entities/definition-runs/ui/run-started-alert";
import { useCanRunGenerators } from "@/entities/generators/ui/hooks/use-can-run-generators";
import { useRunGeneratorMutation } from "@/entities/generators/ui/queries/run-generator.mutation";

export interface GeneratorRunButtonProps extends ButtonProps {
  generatorId: string;
  targetNodeIds?: string[];
  children?: React.ReactNode;
}

export function GeneratorRunButton({
  generatorId,
  targetNodeIds,
  children,
  variant = "active",
  isDisabled,
  ...props
}: GeneratorRunButtonProps) {
  const { isAllowed: canRun } = useCanRunGenerators();
  const { isPending, mutate } = useRunGeneratorMutation();
  const showRunStartedAlert = useShowDefinitionRunStartedAlert();

  const handleRunGenerator = () => {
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
    <Button
      isPending={isPending}
      isDisabled={isDisabled || isPending || !canRun}
      variant={variant}
      onPress={handleRunGenerator}
      {...props}
    >
      <RunButtonLabel isPending={isPending}>{children}</RunButtonLabel>
    </Button>
  );
}
