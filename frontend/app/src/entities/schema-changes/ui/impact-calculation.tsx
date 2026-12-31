import { LinkButton } from "@infrahub/ui";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";

import type { ImpactCalculation } from "@/entities/schema-changes/domain/model/schema-change";
import { useTaskUrls } from "@/entities/tasks/ui/routing/task-urls";

/** What a running calculation is doing, after the title that says it runs; nothing once it ended. */
export function CalculationStage({ calculation }: { calculation: ImpactCalculation | null }) {
  if (calculation?.status !== SchemaChangeImpactStatus.RUNNING || !calculation.stage) return null;
  return <span className="font-normal text-foreground-muted"> · {calculation.stage}</span>;
}

/** Opens the log of the task that ran a calculation, which holds the details of a failed one. */
export function CalculationTaskLink({ calculation }: { calculation: ImpactCalculation | null }) {
  const taskUrls = useTaskUrls();

  if (!calculation?.task_id) return null;
  return (
    <LinkButton
      variant="outline"
      size="xs"
      className="shrink-0"
      href={taskUrls.details(calculation.task_id)}
    >
      View the task log
    </LinkButton>
  );
}
