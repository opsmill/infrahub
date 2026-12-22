import { buttonVariants } from "@infrahub/ui";
import type React from "react";

import {
  SchemaChangeApplicationStatus,
  SchemaChangeImpactStatus,
} from "@/shared/api/graphql/generated/types";
import { DateDisplay } from "@/shared/components/display/date-display";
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
import {
  countFailedValidations,
  getApplySteps,
  getDataEffect,
  getImpactMigrations,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { BranchNameText, Explanation } from "@/entities/schema-changes/ui/explanation";
import {
  CalculationStage,
  CalculationTaskLink,
} from "@/entities/schema-changes/ui/impact-calculation";
import { useGetStagedApplyProgress } from "@/entities/schema-changes/ui/queries/get-staged-apply-progress.query";
import {
  getEffectGroupTitleId,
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
import { RecalculateImpactButton } from "@/entities/schema-changes/ui/staged-schema-change-actions";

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
        aria-label="Migrations of the apply that ended"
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
      return "Running: Apply";
    case "APPLY_FAILED":
      return lastApplyStatus === SchemaChangeApplicationStatus.REFUSED
        ? "Apply was refused"
        : "Apply failed";
    case "NOT_CALCULATED":
      return "The impact is not calculated";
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

function getStatusContent(
  change: SchemaChangeDetail,
  state: StagedState,
  failedOperationCount: number
): StatusContent {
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
        sentence: "The schema changes when the last migration ends.",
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
            View the failed step
          </JumpLink>
        ),
      };
    }
    case "NOT_CALCULATED":
      return {
        title,
        sentence: "Recalculate it to view what applying would do to the data.",
      };
    case "CALCULATING":
      return {
        title: (
          <>
            {title}
            <CalculationStage calculation={impact} />
          </>
        ),
        sentence: "Nothing changes until it ends.",
      };
    case "IMPACT_FAILED":
      return {
        title,
        sentence: impact?.error,
        action: <CalculationTaskLink calculation={impact} />,
      };
    case "INVALID": {
      const invalidCount = impact?.invalid_operations.length ?? 0;
      return {
        title,
        sentence:
          invalidCount > 0 ? (
            <>
              {pluralize(invalidCount, "operation")} no longer fit. Stage the file again or discard
              it.{" "}
              <Explanation label="How it becomes valid again">
                Recalculating makes it valid again once every operation fits the schema of {branch}.
              </Explanation>
            </>
          ) : (
            impact?.schema_error
          ),
        action: invalidCount > 0 && (
          <JumpLink targetId={getEffectGroupTitleId("FAILED")} className={JUMP_BUTTON}>
            View the operations that no longer fit
          </JumpLink>
        ),
      };
    }
    case "OUT_OF_DATE":
      return {
        title,
        sentence: (
          <>The schema of {branch} changed since. Recalculate to view the current impact.</>
        ),
      };
    case "WOULD_FAIL": {
      const validations = pluralize(impact ? countFailedValidations(impact) : 0, "validation");
      return {
        title,
        sentence: (
          <>
            {failedOperationCount > 0
              ? `${pluralize(failedOperationCount, "operation")} would make ${validations} fail.`
              : `Applying would make ${validations} fail.`}{" "}
            <Explanation label="How to fix it">
              Fix the objects or the schema file, then recalculate the impact.
            </Explanation>
          </>
        ),
        action: (
          <JumpLink targetId={IMPACT_VALIDATIONS_ID} className={JUMP_BUTTON}>
            View the failing objects
          </JumpLink>
        ),
      };
    }
    case "READY":
      return { title, sentence: "Every object meets the staged schema." };
  }
}

export function StagedStatusRow({
  change,
  state,
  failedOperationCount,
}: StagedRowProps & {
  /** The operations that a validation of the impact names as the cause of its failure. */
  failedOperationCount: number;
}) {
  const { icon, tone } = STAGED_STATE_LOOK[state];
  const { title, sentence, action } = getStatusContent(change, state, failedOperationCount);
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
        {runningApply && <ApplyProgress change={change} step={runningApply} />}
      </div>
      {action}
    </SummaryRow>
  );
}

function CalculatedAt({ date }: { date: string }) {
  return (
    <DateDisplay
      date={date}
      fullTimestamp
      containerClassName="inline-flex"
      className="text-sm tabular-nums"
    />
  );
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
  if (state === "IMPACT_FAILED") {
    return (
      <SummaryRow id={IMPACT_DATA_ROW_ID} icon="mdi:database-outline">
        <span>
          Impact calculation failed on {branch}{" "}
          <span className="text-foreground-muted">
            · <CalculatedAt date={impact.calculated_at} />
          </span>
        </span>
      </SummaryRow>
    );
  }
  return (
    <SummaryRow id={IMPACT_DATA_ROW_ID} icon="mdi:database-outline">
      <span>
        Impact calculated on {branch}{" "}
        <span className="text-foreground-muted">
          · <CalculatedAt date={impact.calculated_at} />
          {state !== "OUT_OF_DATE" && (
            <>
              {" "}
              <Explanation label="When the impact is calculated again">
                Apply calculates it again first.
              </Explanation>
            </>
          )}
        </span>
      </span>
    </SummaryRow>
  );
}

/** The objects of the kinds that the impact reads changed after it was calculated. */
export function ChangedSinceRow() {
  return (
    <SummaryRow icon="mdi:update">
      <span className="text-foreground-muted">
        Objects changed since this calculation{" "}
        <Explanation label="Which objects">Objects of the kinds that the impact reads.</Explanation>
      </span>
    </SummaryRow>
  );
}

/** Infrahub stopped reading the data changes made after the calculation before it found one of the kinds that the impact reads. */
export function DataNotCheckedRow({ change, state }: StagedRowProps) {
  return (
    <SummaryRow icon="mdi:help-circle-outline">
      <span className="min-w-0 grow basis-72 text-foreground-muted">
        Infrahub couldn't check whether data changed since the calculation. Recalculate the impact
        to be sure.
      </span>
      <RecalculateImpactButton change={change} state={state} size="xs" variant="outline">
        Recalculate
      </RecalculateImpactButton>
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
  const failedValidations = countFailedValidations(impact);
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
  if (failedValidations > 0) {
    clauses.push(
      <>
        make <Count count={failedValidations} word="validation" /> fail
      </>
    );
  }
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
