import { buttonVariants } from "@infrahub/ui";
import React from "react";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { CopyToClipboardButton } from "@/shared/components/buttons/copy-to-clipboard-button";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { Link } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import type {
  SchemaChangeDetail,
  SchemaChangeParent,
} from "@/entities/schema-changes/domain/model/schema-change";
import type { OperationEffect } from "@/entities/schema-changes/domain/model/schema-operation-effect";
import type { StagedState } from "@/entities/schema-changes/domain/model/staged-schema-change";
import {
  formatSchemaChangeVersion,
  getSchemaChangeTitle,
} from "@/entities/schema-changes/domain/rules/schema-change-history";
import {
  countApplicationsByType,
  countStepMigrations,
  getDataBranches,
  getFailedStep,
  getRunningStep,
  hasFailingNodes,
} from "@/entities/schema-changes/domain/rules/schema-change-summary";
import {
  groupOperationsByEffect,
  type OperationFailures,
} from "@/entities/schema-changes/domain/rules/schema-operation-effect";
import { countImpactMigrations } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { ApplyAttemptsRow } from "@/entities/schema-changes/ui/apply-attempts";
import { BranchNameText } from "@/entities/schema-changes/ui/explanation";
import { useSchemaChangeLink } from "@/entities/schema-changes/ui/hooks/use-schema-change-link";
import { MergeAttemptSummaryRow } from "@/entities/schema-changes/ui/merge-attempt";
import { OnMainSummaryRow } from "@/entities/schema-changes/ui/on-main-summary-row";
import { useGetSchemaChangeOperations } from "@/entities/schema-changes/ui/queries/get-schema-change-operations.query";
import {
  EFFECT_DOT,
  type EffectTense,
  formatEnumValue,
  getApplicationTitle,
  getEffectGroupTitleId,
  getEffectTense,
  getSourceLabel,
  getStatusLook,
  getStepCardId,
  STATUS_TONE_BADGE,
  STATUS_TONE_SURFACE,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";
import {
  Count,
  Highlight,
  JumpLink,
  SummaryRow,
} from "@/entities/schema-changes/ui/schema-change-summary-parts";
import { StagedSchemaChangeActions } from "@/entities/schema-changes/ui/staged-schema-change-actions";
import {
  ChangedSinceRow,
  DataNotCheckedRow,
  ImpactDataRow,
  ImpactRow,
  StagedStatusRow,
} from "@/entities/schema-changes/ui/staged-schema-change-summary";

const EFFECT_WORDS: Record<EffectTense, Record<OperationEffect, string>> = {
  PAST: {
    FAILED: "failed",
    DELETED_DATA: "with migrations for removal",
    CHANGED_DATA: "with migrations for other changes",
    NO_DATA_CHANGE: "with no data change",
    DATA_NOT_COUNTED: "with unknown data impact",
    NO_MIGRATION: "with no migration",
  },
  PLANNED: {
    FAILED: "would fail or no longer fit",
    DELETED_DATA: "would delete data",
    CHANGED_DATA: "would change data",
    NO_DATA_CHANGE: "with no data change",
    DATA_NOT_COUNTED: "with unknown data impact",
    NO_MIGRATION: "with no planned migration",
  },
};

function BranchList({ branches }: { branches: string[] }) {
  return branches.map((branch, index) => (
    <span key={branch}>
      {index > 0 && (index === branches.length - 1 ? " and " : ", ")}
      <Highlight>
        <BranchNameText name={branch} />
      </Highlight>
    </span>
  ));
}

function StatusRow({ change }: { change: SchemaChangeDetail }) {
  const { icon, tone } = getStatusLook(change.status);
  const rowClassName = STATUS_TONE_SURFACE[tone];
  const iconClassName = STATUS_TONE_TEXT[tone];

  if (change.status === SchemaChangeStatus.FAILED) {
    const failed = getFailedStep(change.steps.items);
    return (
      <SummaryRow icon={icon} iconClassName={iconClassName} className={rowClassName}>
        <div className="flex min-w-0 grow basis-72 flex-col gap-0.5">
          <span className="font-semibold text-danger">
            {failed ? `${getApplicationTitle(failed.step.application)} failed` : "Failed"}
          </span>
          {failed && <span className="break-words text-foreground">{failed.error}</span>}
        </div>
        {failed && (
          <JumpLink
            targetId={getStepCardId(failed.step.id)}
            className={buttonVariants({ variant: "outline", size: "xs" })}
          >
            {hasFailingNodes(failed.step) ? "View the failing objects" : "View the failed step"}
          </JumpLink>
        )}
      </SummaryRow>
    );
  }

  if (change.status === SchemaChangeStatus.RUNNING) {
    const running = getRunningStep(change.steps.items);
    return (
      <SummaryRow icon={icon} iconClassName={iconClassName} className={rowClassName}>
        <span>
          <span className="font-semibold text-info">Running</span>
          {running && <>: {getApplicationTitle(running.application)}</>}
        </span>
      </SummaryRow>
    );
  }

  if (change.status === SchemaChangeStatus.APPLIED) {
    return (
      <SummaryRow icon={icon} iconClassName={iconClassName} className={rowClassName}>
        <span className="inline-flex flex-wrap items-center gap-x-1">
          <span className="font-semibold text-success">Applied</span> to{" "}
          <Highlight>
            <BranchNameText name={change.branch} />
          </Highlight>
          {change.applied_at && (
            <>
              {" "}
              on{" "}
              <DateDisplay
                date={change.applied_at}
                fullTimestamp
                containerClassName="inline-flex"
                className="text-sm tabular-nums"
              />
            </>
          )}
        </span>
      </SummaryRow>
    );
  }

  return (
    <SummaryRow icon={icon} iconClassName={iconClassName} className={rowClassName}>
      <span className="font-semibold">{formatEnumValue(change.status)}</span>
    </SummaryRow>
  );
}

function DataRow({ change }: { change: SchemaChangeDetail }) {
  const branches = getDataBranches(change.steps.items);
  const isEveryStepRead = change.steps.items.length === change.steps.count;

  return (
    <SummaryRow icon="mdi:database-outline">
      {branches.length === 0 ? (
        <span className="text-foreground-muted">
          No load or merge has run this schema change yet.
        </span>
      ) : (
        <span>
          Ran on the data of <BranchList branches={branches} />{" "}
          <span className="text-foreground-muted">
            in{" "}
            {isEveryStepRead ? (
              countApplicationsByType(change.steps.items).map(({ type, count }, index) => (
                <span key={type}>
                  {index > 0 && ", "}
                  <Count count={count} word={type.toLowerCase()} />
                </span>
              ))
            ) : (
              <Count count={change.steps.count} word="step" />
            )}
          </span>
        </span>
      )}
    </SummaryRow>
  );
}

function CountsRow({
  change,
  migrationCount,
  failures,
}: {
  change: SchemaChangeDetail;
  /** The migrations of the schema change, or null when the page does not know them all. */
  migrationCount: number | null;
  failures: OperationFailures;
}) {
  // The same first page that the operations below read, so both show the same groups.
  const { data } = useGetSchemaChangeOperations({
    schemaChangeId: change.id,
    offset: 0,
  });
  const groups =
    data && data.items.length === data.count
      ? groupOperationsByEffect(data.items, failures, change.status === SchemaChangeStatus.STAGED)
      : [];

  return (
    <SummaryRow icon="mdi:format-list-bulleted">
      <span className="text-foreground-muted">
        <Count count={change.operation_count} word="operation" />
        {migrationCount !== null && (
          <>
            {" · "}
            <Count count={migrationCount} word="migration" />
          </>
        )}
      </span>
      {groups.length > 0 && (
        <ul aria-label="Operations by effect" className="flex flex-wrap gap-x-3 gap-y-1">
          {groups.map(({ effect, operations }) => (
            <li key={effect}>
              <JumpLink
                targetId={getEffectGroupTitleId(effect)}
                className="inline-flex items-center gap-1.5 rounded-md underline decoration-dotted underline-offset-2 hover:decoration-solid"
              >
                <span
                  aria-hidden="true"
                  className={classNames("size-2 rounded-full", EFFECT_DOT[effect])}
                />
                <span>
                  <span className="font-semibold tabular-nums">
                    {formatNumberDisplay(operations.length)}
                  </span>{" "}
                  {EFFECT_WORDS[getEffectTense(change.status)][effect]}
                </span>
              </JumpLink>
            </li>
          ))}
        </ul>
      )}
    </SummaryRow>
  );
}

/** The revision that the schema change follows, as a link that opens it, with its branch when it belongs to another one. */
function ParentRevision({
  change,
  parent,
}: {
  change: SchemaChangeDetail;
  parent: SchemaChangeParent;
}) {
  const link = useSchemaChangeLink(parent.id, parent.branch);
  const isOtherBranch = parent.branch !== change.branch;

  return (
    <span>
      Follows revision{" "}
      <Link to={link} className="font-mono">
        {formatSchemaChangeVersion(parent.version)}
      </Link>
      {isOtherBranch && (
        <>
          {" "}
          of <span className="wrap-anywhere font-mono">{parent.branch}</span>
        </>
      )}
    </span>
  );
}

interface SchemaChangeSummaryFrameProps {
  /** The control that moves to the newer or the older schema change. */
  navigation: React.ReactNode;
  /** The first line, before the control. */
  header?: React.ReactNode;
  /** The lines under the first line. */
  meta?: React.ReactNode;
  children?: React.ReactNode;
  labelledBy?: string;
}

/**
 * The card of the summary. The control ends its first line in every state, so it stays in place
 * while the next schema change loads; in a narrow card the title takes a line of its own under it.
 */
export function SchemaChangeSummaryFrame({
  navigation,
  header,
  meta,
  children,
  labelledBy,
}: SchemaChangeSummaryFrameProps) {
  return (
    <section
      aria-labelledby={labelledBy}
      className="@container flex flex-col overflow-hidden rounded-lg border bg-content"
    >
      <div className="flex flex-col gap-2 p-4 sm:p-5">
        <div className="flex min-h-7 flex-wrap items-start gap-x-3 gap-y-2">
          {header}
          <div className="@2xl:order-4 order-3 ml-auto flex h-7 shrink-0 items-center">
            {navigation}
          </div>
        </div>
        {meta}
      </div>
      {children}
    </section>
  );
}

interface SchemaChangeSummaryProps {
  change: SchemaChangeDetail;
  /** Where a staged schema change stands; null for a schema change of any other status. */
  stagedState: StagedState | null;
  /** The operations that a failed validation marks as failed. */
  failures: OperationFailures;
  /** Whether the title takes the focus when the summary shows. */
  isTitleFocused: boolean;
  navigation: React.ReactNode;
  /** Called once a staged schema change is discarded, so the page leaves it. */
  onDiscarded: () => void;
}

function StagedRows({
  change,
  state,
  failures,
}: {
  change: SchemaChangeDetail;
  state: StagedState;
  failures: OperationFailures;
}) {
  const impact = change.impact;
  const isImpactKnown =
    !!impact && !["APPLYING", "NOT_CALCULATED", "CALCULATING", "IMPACT_FAILED"].includes(state);

  return (
    <>
      <StagedStatusRow
        change={change}
        state={state}
        failedOperationCount={new Set(failures.positions).size}
      />
      <ApplyAttemptsRow change={change} />
      <ImpactDataRow change={change} state={state} />
      {isImpactKnown && impact.data_changed && <ChangedSinceRow />}
      {isImpactKnown && impact.data_changed === null && state !== "OUT_OF_DATE" && (
        <DataNotCheckedRow change={change} state={state} />
      )}
      <CountsRow
        change={change}
        migrationCount={isImpactKnown ? countImpactMigrations(impact) : null}
        failures={failures}
      />
      {isImpactKnown && <ImpactRow impact={impact} />}
    </>
  );
}

export function SchemaChangeSummary({
  change,
  stagedState,
  failures,
  isTitleFocused,
  navigation,
  onDiscarded,
}: SchemaChangeSummaryProps) {
  // A staged schema change keeps its status while it is applied, so its badge reads the apply.
  const badgeStatus = stagedState === "APPLYING" ? SchemaChangeStatus.RUNNING : change.status;
  const { icon, tone } = getStatusLook(badgeStatus);
  const titleRef = React.useRef<HTMLHeadingElement>(null);

  React.useEffect(() => {
    if (isTitleFocused) titleRef.current?.focus({ preventScroll: true });
  }, [isTitleFocused]);

  const title = getSchemaChangeTitle(change);

  return (
    <SchemaChangeSummaryFrame
      labelledBy="schema-change-title"
      navigation={navigation}
      header={
        <>
          {change.version !== null && (
            <span className="order-1 mt-1 shrink-0 rounded-full bg-foreground px-2 py-0.5 font-mono font-semibold text-content text-xs tabular-nums">
              <span className="sr-only">Revision </span>
              {formatSchemaChangeVersion(change.version)}
            </span>
          )}
          {/* At most two lines, so a long title never moves the control at the end of the first line. */}
          <h2
            ref={titleRef}
            id="schema-change-title"
            tabIndex={-1}
            title={title}
            className="@2xl:order-2 order-4 line-clamp-2 min-w-0 grow @2xl:basis-0 basis-full text-pretty break-words font-semibold text-lg leading-7 outline-none"
          >
            {title}
          </h2>
          <Badge
            variant={STATUS_TONE_BADGE[tone]}
            className="@2xl:order-3 order-2 mt-0.5 shrink-0 gap-1"
          >
            <Icon icon={icon} aria-hidden="true" />
            {formatEnumValue(badgeStatus)}
          </Badge>
        </>
      }
      meta={
        <>
          <div className="flex min-w-0 items-center gap-0.5 text-foreground-muted text-xs">
            <span className="wrap-anywhere font-mono">{change.name}</span>
            <CopyToClipboardButton
              data={change.name}
              aria-label="Copy the schema change name"
              // The pseudo-element makes a 40 by 40 target around the 28-pixel button.
              className="relative text-foreground-muted before:absolute before:-inset-1.5"
            />
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-foreground-muted text-xs">
            <span className="inline-flex items-center gap-1">
              Created
              <DateDisplay
                date={change.created_at}
                fullTimestamp
                containerClassName="inline-flex"
                className="tabular-nums"
              />
            </span>
            <span>Source: {getSourceLabel(change.source)}</span>
            {change.parent && <ParentRevision change={change} parent={change.parent} />}
            {change.expected_version !== null && (
              <span>
                Becomes{" "}
                <span className="font-mono">
                  {formatSchemaChangeVersion(change.expected_version)}
                </span>{" "}
                if applied now
              </span>
            )}
          </div>
        </>
      }
    >
      <ul aria-label="Result of the schema change" className="flex flex-col divide-y border-t">
        {stagedState ? (
          <StagedRows change={change} state={stagedState} failures={failures} />
        ) : (
          <>
            <StatusRow change={change} />
            <MergeAttemptSummaryRow change={change} />
            <OnMainSummaryRow change={change} />
            <DataRow change={change} />
            <CountsRow
              change={change}
              migrationCount={countStepMigrations(change.steps)}
              failures={failures}
            />
          </>
        )}
      </ul>
      {stagedState && (
        <StagedSchemaChangeActions change={change} state={stagedState} onDiscarded={onDiscarded} />
      )}
    </SchemaChangeSummaryFrame>
  );
}
