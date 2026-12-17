import { Button, type ButtonProps } from "@infrahub/ui";
import type React from "react";

import { useRunGeneratorMutation } from "@/entities/generators/ui/queries/run-generator.mutation";
import { RunButtonLabel } from "@/entities/groups/ui/run-button-label";
import { useShowDefinitionRunStartedAlert } from "@/entities/groups/ui/run-started-alert";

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
  ...props
}: GeneratorRunButtonProps) {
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
      isDisabled={isPending}
      variant={variant}
      onPress={handleRunGenerator}
      {...props}
    >
      <RunButtonLabel isPending={isPending}>{children}</RunButtonLabel>
    </Button>
  );
}
