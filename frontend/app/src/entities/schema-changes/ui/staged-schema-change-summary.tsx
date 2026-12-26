import { Button, buttonVariants } from "@infrahub/ui";
import type React from "react";

import {
  SchemaChangeApplicationStatus,
  SchemaChangeImpactStatus,
} from "@/shared/api/graphql/generated/types";
import MultipleProgressBar from "@/shared/components/stats/multiple-progress-bar";
import { formatNumberDisplay } from "@/shared/utils/number";
import { pluralize } from "@/shared/utils/string";

import type {
  SchemaChangeDetail,
  SchemaChangeImpact,
  SchemaChangeStep,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  DELETED_UNITS,
  type StagedState,
} from "@/entities/schema-changes/domain/model/staged-schema-change";
import { getCalculationWarning } from "@/entities/schema-changes/domain/rules/impact-calculation";
import {
  getApplySteps,
  getDataEffect,
  getFailedImpactValidations,
  getImpactMigrations,
  getImpactValidationSteps,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { CalculationTime } from "@/entities/schema-changes/ui/calculation-time";
import { BranchNameText, Explanation } from "@/entities/schema-changes/ui/explanation";
import {
  CalculationStage,
  CalculationTaskLink,
} from "@/entities/schema-changes/ui/impact-calculation";
import { useOperationTarget } from "@/entities/schema-changes/ui/operation-target";
import { useGetStagedApplyProgress } from "@/entities/schema-changes/ui/queries/get-staged-apply-progress.query";
import {
  getMissingRequiredAttribute,
  getStepCardId,
  STAGED_STATE_LOOK,
  STATUS_TONE_SURFACE,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";
import {
  Count,
  Highlight,
  JumpLink,
  SummaryRow,
} from "@/entities/schema-changes/ui/schema-change-summary-parts";

/** The ID of the section that lists the validations of the impact, which the summary links to. */
export const IMPACT_VALIDATIONS_ID = "schema-change-impact-validations";

/** The ID of the row that says when the impact was calculated. */
export const IMPACT_DATA_ROW_ID = "schema-change-impact-data";

export const JUMP_BUTTON = buttonVariants({ variant: "outline", size: "xs" });

function ApplyProgress({ change, step }: { change: SchemaChangeDetail; step: SchemaChangeStep }) {
  const { data } = useGetStagedApplyProgress({
    schemaChangeId: change.id,
    stepId: step.id,
    stepOffset: change.steps.items.indexOf(step),
    updatedAt: step.application.updated_at,
  });
  if (!data || data.total === 0) return null;

  return (
    <span className="mt-1.5 flex w-full flex-col gap-1">
      <MultipleProgressBar
        aria-label="Completed migrations"
        max={data.total}
        value={data.done}
        className="bg-border"
        elements={[{ value: (data.done / data.total) * 100, color: "var(--info)" }]}
      />
      <span className="text-foreground-muted text-xs tabular-nums">
        {formatNumberDisplay(data.done)} of {pluralize(data.total, "migration")} done
      </span>
    </span>
  );
}

interface StagedRowProps {
  change: SchemaChangeDetail;
  state: StagedState;
}

interface StatusContent {
  title: React.ReactNode;
  sentence: React.ReactNode;
  action?: React.ReactNode;
}

/** Where a staged schema change stands, in the words of the title of its status row. */
export function getStagedStateTitle(
  state: StagedState,
  lastApplyStatus: SchemaChangeApplicationStatus | null,
  impactStatus?: SchemaChangeImpactStatus
): string {
  switch (state) {
    case "APPLYING":
      return "Applying schema…";
    case "APPLY_FAILED":
      return lastApplyStatus === SchemaChangeApplicationStatus.REFUSED
        ? "Apply was refused"
        : "Apply failed";
    case "NOT_CALCULATED":
      return "Impact not calculated";
    case "CALCULATING":
      return impactStatus === SchemaChangeImpactStatus.WAITING
        ? "Waiting for a worker to calculate the impact…"
        : "Calculating the impact…";
    case "IMPACT_FAILED":
      return "The impact could not be calculated";
    case "INVALID":
      return "The staged schema is invalid";
    case "OUT_OF_DATE":
      return "The impact is out of date";
    case "WOULD_FAIL":
      return "Applying would fail";
    case "READY":
      return "Ready to apply";
  }
}

function useStatusContent(change: SchemaChangeDetail, state: StagedState): StatusContent {
  const { setTarget } = useOperationTarget();
  const branch = (
    <Highlight>
      <BranchNameText name={change.branch} />
    </Highlight>
  );
  const impact = change.impact;
  const lastApply = getApplySteps(change).at(-1);
  const title = getStagedStateTitle(state, lastApply?.application.status ?? null, impact?.status);

  switch (state) {
    case "APPLYING":
      return {
        title,
        sentence: "Changes take effect when all migrations succeed.",
      };
    case "APPLY_FAILED": {
      const isRefused = lastApply?.application.status === SchemaChangeApplicationStatus.REFUSED;
      // The row of the apply attempts, right below, gives the error with the migrations it stopped.
      return {
        title,
        sentence: isRefused
          ? "The schema did not change. It stays staged."
          : "Rolled back. The schema stays staged.",
        action: lastApply && (
          <JumpLink targetId={getStepCardId(lastApply.id)} className={JUMP_BUTTON}>
            View the failed run
          </JumpLink>
        ),
      };
    }
    case "NOT_CALCULATED":
      return {
        title,
        sentence: "Calculate the impact to see which objects would change.",
      };
    case "CALCULATING":
      return {
        title: (
          <>
            {title}
            <CalculationStage calculation={impact} />
          </>
        ),
        sentence: "This calculation leaves the schema and data unchanged.",
      };
    case "IMPACT_FAILED":
      return {
        title,
        sentence: impact?.error,
        action: <CalculationTaskLink calculation={impact} />,
      };
    case "INVALID": {
      const invalidCount = impact?.invalid_operations.length ?? 0;
      const firstInvalid = impact?.invalid_operations[0];
      return {
        title,
        sentence:
          invalidCount > 0 ? (
            <>
              {pluralize(invalidCount, "operation")} no longer {invalidCount === 1 ? "fits" : "fit"}{" "}
              the schema on {branch}. Stage a corrected schema or discard this one.
            </>
          ) : (
            impact?.schema_error
          ),
        action: firstInvalid && (
          <Button
            size="xs"
            variant="outline"
            onPress={() =>
              setTarget({ schemaChangeId: change.id, position: firstInvalid.position })
            }
          >
            View affected operations
          </Button>
        ),
      };
    }
    case "OUT_OF_DATE":
      return {
        title,
        sentence: (
          <>
            The schema{impact?.data_changed && " and data"} on {branch} changed. Recalculate the
            impact before applying.
          </>
        ),
      };
    case "WOULD_FAIL": {
      const failed = impact ? getFailedImpactValidations(impact) : [];
      const singleFailure = failed.length === 1 ? failed[0] : undefined;
      const count = singleFailure?.failing_nodes.total ?? 0;
      if (singleFailure && count > 0) {
        const field = getMissingRequiredAttribute(singleFailure);
        const objects = pluralize(count, "object");
        return {
          title: field ? (
            <>
              {objects} {count === 1 ? "is" : "are"} missing{" "}
              <code className="wrap-anywhere">{field}</code>
            </>
          ) : (
            `${objects} ${count === 1 ? "fails" : "fail"} validation`
          ),
          sentence: field
            ? "Set a value on each object, then recalculate the impact before applying."
            : "Fix the affected objects, then recalculate the impact before applying.",
          action: (
            <JumpLink targetId={IMPACT_VALIDATIONS_ID} className={JUMP_BUTTON}>
              View failing objects
            </JumpLink>
          ),
        };
      }
      return {
        title,
        sentence: "Review the issues below, then recalculate the impact before applying.",
        action: getImpactValidationSteps(impact).length > 0 && (
          <JumpLink targetId={IMPACT_VALIDATIONS_ID} className={JUMP_BUTTON}>
            View validation results
          </JumpLink>
        ),
      };
    }
    case "READY":
      return { title, sentence: "All validations passed when the impact was calculated." };
  }
}

export function StagedStatusRow({ change, state }: StagedRowProps) {
  const { icon, tone } = STAGED_STATE_LOOK[state];
  const { title, sentence, action } = useStatusContent(change, state);
  const runningApply = state === "APPLYING" ? getApplySteps(change).at(-1) : undefined;

  return (
    <SummaryRow
      icon={icon}
      iconClassName={STATUS_TONE_TEXT[tone]}
      className={STATUS_TONE_SURFACE[tone]}
    >
      <div className="flex min-w-0 grow basis-72 flex-col gap-0.5">
        <span className={`font-semibold ${STATUS_TONE_TEXT[tone]}`}>{title}</span>
        {sentence && <span className="break-words text-foreground">{sentence}</span>}
        {runningApply && (
          <>
            <ApplyProgress change={change} step={runningApply} />
            <span className="text-foreground-muted text-xs">
              If the worker stopped, ask an administrator to confirm that the apply is no longer
              running, then use <code className="wrap-anywhere">infrahub recover apply BRANCH</code>{" "}
              with this branch’s name.
            </span>
          </>
        )}
      </div>
      {action}
    </SummaryRow>
  );
}

function getImpactNotice(impact: SchemaChangeImpact) {
  switch (getCalculationWarning(impact)) {
    case "OUT_OF_DATE":
      return "The schema changed after this calculation. Recalculate the impact before applying.";
    case "UNKNOWN":
      return "Could not confirm whether data changed after this calculation.";
    case "DATA_CHANGED":
      return "Data changed since the calculation.";
    default:
      return null;
  }
}

/** On which data the impact was calculated, as a past schema change says which data it ran on. */
export function ImpactDataRow({ change, state }: StagedRowProps) {
  const branch = (
    <Highlight>
      <BranchNameText name={change.branch} />
    </Highlight>
  );
  const impact = change.impact;

  if (state === "APPLYING") {
    return (
      <SummaryRow id={IMPACT_DATA_ROW_ID} icon="mdi:database-outline">
        <span>Runs on {branch}</span>
      </SummaryRow>
    );
  }
  if (state === "CALCULATING") {
    return (
      <SummaryRow id={IMPACT_DATA_ROW_ID} icon="mdi:database-outline">
        <span>
          {impact?.status === SchemaChangeImpactStatus.WAITING
            ? "Impact calculation queued for"
            : "Calculating the impact on"}{" "}
          {branch}
        </span>
      </SummaryRow>
    );
  }
  if (!impact) {
    return (
      <SummaryRow id={IMPACT_DATA_ROW_ID} icon="mdi:database-outline">
        <span className="text-foreground-muted">No impact calculated on {branch} yet.</span>
      </SummaryRow>
    );
  }
  const failed = impact.status === SchemaChangeImpactStatus.FAILED;
  return (
    <SummaryRow id={IMPACT_DATA_ROW_ID} icon="mdi:database-outline">
      <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
        <span>
          {failed ? "Impact calculation failed on" : "Impact calculated on"} {branch}
        </span>
        <span className="inline-flex items-center gap-1">
          <CalculationTime
            date={impact.calculated_at}
            notice={failed ? null : getImpactNotice(impact)}
          />
          {!failed && state !== "OUT_OF_DATE" && (
            <Explanation label="When the impact is calculated again">
              Infrahub recalculates the impact before applying the schema.
            </Explanation>
          )}
        </span>
      </span>
    </SummaryRow>
  );
}

/** The objects of the kinds that the impact reads changed after it was calculated. */
export function ChangedSinceRow() {
  return (
    <SummaryRow
      icon="mdi:update"
      iconClassName="text-warning"
      className={STATUS_TONE_SURFACE.warning}
    >
      <span className="text-warning">
        Data changed since the calculation{" "}
        <Explanation label="Which objects">Objects of the kinds that the impact reads.</Explanation>
      </span>
    </SummaryRow>
  );
}

/** Infrahub stopped reading the data changes made after the calculation before it found one of the kinds that the impact reads. */
export function DataNotCheckedRow() {
  return (
    <SummaryRow
      icon="mdi:help-circle-outline"
      iconClassName="text-warning"
      className={STATUS_TONE_SURFACE.warning}
    >
      <span className="min-w-0 grow basis-72 text-warning">
        Infrahub couldn't check whether data changed since the calculation. Recalculate the impact
        to be sure.
      </span>
    </SummaryRow>
  );
}

function joinClauses(clauses: React.ReactNode[], lastJoin: string): React.ReactNode {
  return clauses.map((clause, index) => (
    <span key={index}>
      {index > 0 && (index === clauses.length - 1 ? lastJoin : ", ")}
      {clause}
    </span>
  ));
}

/** What applying would do to the data, in one sentence. */
export function ImpactRow({ impact }: { impact: SchemaChangeImpact }) {
  const migrations = getImpactMigrations(impact);
  const incomplete =
    impact.steps.items.length < impact.steps.count ||
    impact.steps.items.some(
      (step) =>
        step.migrations.items.length < step.migrations.count ||
        step.validations.items.length < step.validations.count
    );
  const { changedNodes, deleted, isLowerBound } = getDataEffect(migrations);
  const unknown = incomplete || migrations.some((migration) => migration.kind_counts === null);
  const deletedUnits = DELETED_UNITS.filter((unit) => deleted[unit] > 0);

  const clauses: React.ReactNode[] = [];
  if (deletedUnits.length > 0) {
    clauses.push(
      <>
        delete {unknown ? "at least " : ""}
        {joinClauses(
          deletedUnits.map((unit) => <Count key={unit} count={deleted[unit]} word={unit} />),
          " and "
        )}
      </>
    );
  }
  if (changedNodes > 0) {
    clauses.push(
      <>
        change {isLowerBound || incomplete ? "at least " : ""}
        <Count count={changedNodes} word="object" />
      </>
    );
  }
  if (!clauses.length && !unknown && getFailedImpactValidations(impact).length > 0) return null;

  // A list of deletions already holds an "and", so the last clause takes a comma before its own.
  const lastJoin = deletedUnits.length > 1 && clauses.length > 1 ? ", and " : " and ";

  return (
    <SummaryRow icon="mdi:database-edit-outline">
      <span className="text-foreground-muted">
        {clauses.length === 0 ? (
          unknown ? (
            "The data impact could not be fully counted."
          ) : (
            "Applying would change no data"
          )
        ) : (
          <>
            Applying would {joinClauses(clauses, lastJoin)}
            {unknown && ". Some impact counts are unknown."}
          </>
        )}
      </span>
    </SummaryRow>
  );
}
