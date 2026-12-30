import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { DateDisplay } from "@/shared/components/display/date-display";
import { pluralize } from "@/shared/utils/string";

import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import { getApplyAttempts } from "@/entities/schema-changes/domain/rules/apply-attempts";
import {
  getMigrationErrors,
  getUnrepeatedErrors,
} from "@/entities/schema-changes/domain/rules/attempt-errors";
import { getImpactValidationSteps } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import {
  AttemptError,
  AttemptStatusText,
  NotAppliedMigrations,
} from "@/entities/schema-changes/ui/attempt-parts";
import { JumpLink, SummaryRow } from "@/entities/schema-changes/ui/schema-change-summary-parts";
import {
  IMPACT_DATA_ROW_ID,
  IMPACT_VALIDATIONS_ID,
  JUMP_BUTTON,
} from "@/entities/schema-changes/ui/staged-schema-change-summary";

/** A row of the staged card: the applies that ended without changing the branch, the newest first. */
export function ApplyAttemptsRow({ change }: { change: SchemaChangeDetail }) {
  const attempts = getApplyAttempts(change.steps.items, change.impact);
  // The section of the failing objects shows only when the impact ran validations.
  const validationSteps = getImpactValidationSteps(change.impact);
  const hasVisibleFailures = validationSteps.some((step) =>
    step.validations.items.some((validation) => validation.failing_nodes.items.length > 0)
  );
  if (attempts.length === 0) return null;

  return (
    <SummaryRow
      icon="mdi:history"
      iconClassName={attempts[0]?.status === "FAILED" ? "text-danger" : undefined}
    >
      <div className="flex min-w-0 grow flex-col gap-2">
        <span className="font-medium">
          {pluralize(attempts.length, "apply attempt")} that did not change the branch
        </span>
        <ol className="flex flex-col gap-3">
          {attempts.map((attempt) => (
            <li key={attempt.id} className="flex min-w-0 flex-col gap-1.5">
              <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                <AttemptStatusText status={attempt.status} prefix="Apply" className="text-sm" />
                <DateDisplay
                  date={attempt.at}
                  fullTimestamp
                  className="text-xs text-foreground-muted"
                />
              </span>
              {getUnrepeatedErrors([attempt.error], getMigrationErrors(attempt.migrations)).map(
                (error) => (
                  <AttemptError key={error} isRaw>
                    {error}
                  </AttemptError>
                )
              )}
              {attempt.failing_objects === "CURRENT_IMPACT" && validationSteps.length > 0 && (
                <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-foreground-muted">
                  {hasVisibleFailures && (
                    <span>The current impact lists the objects that failed.</span>
                  )}
                  <JumpLink targetId={IMPACT_VALIDATIONS_ID} className={JUMP_BUTTON}>
                    {hasVisibleFailures ? "View the failing objects" : "View validation results"}
                  </JumpLink>
                </span>
              )}
              {attempt.failing_objects === "NO_LONGER_STORED" && change.impact && (
                <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-foreground-muted">
                  <span>
                    The failing objects for this run are no longer available
                    {change.impact.status === SchemaChangeImpactStatus.DONE && (
                      <>
                        {" "}
                        because the impact was recalculated on{" "}
                        <DateDisplay
                          date={change.impact.calculated_at}
                          fullTimestamp
                          containerClassName="inline"
                        />
                      </>
                    )}
                    .
                  </span>
                  <JumpLink targetId={IMPACT_DATA_ROW_ID} className={JUMP_BUTTON}>
                    View the current impact
                  </JumpLink>
                </span>
              )}
              {attempt.migrations.length > 0 && (
                <NotAppliedMigrations migrations={attempt.migrations} />
              )}
            </li>
          ))}
        </ol>
      </div>
    </SummaryRow>
  );
}
