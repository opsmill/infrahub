import { Button } from "@infrahub/ui";
import { type ReactNode, useState } from "react";

import { Icon } from "@/shared/components/display/icon";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import type { SchemaChangeSummary } from "@/entities/schema-changes/domain/model/schema-change";
import {
  countResultFailingNodes,
  getMergeCheckState,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import {
  findRevisionMergeStep,
  isCheckedAfterAttempt,
  isMergeAttemptShown,
} from "@/entities/schema-changes/domain/rules/merge-application";
import {
  formatSchemaChangeVersion,
  getSchemaChangeTitle,
} from "@/entities/schema-changes/domain/rules/schema-change-history";
import {
  getMergeAttemptEnding,
  getMergeAttemptSentence,
} from "@/entities/schema-changes/ui/attempt.view";
import { AttemptStatusText } from "@/entities/schema-changes/ui/attempt-parts";
import { EndedAt, MergeAttemptDetails } from "@/entities/schema-changes/ui/merge-attempt";
import { CheckTime } from "@/entities/schema-changes/ui/on-main-summary-row";
import { useGetAllSchemaChanges } from "@/entities/schema-changes/ui/queries/get-all-schema-changes.query";
import { useGetMergeApplication } from "@/entities/schema-changes/ui/queries/get-merge-application.query";
import { MERGE_ORDER_SHOWN_STEP } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { useResultOnMain, useRevisionOnMain } from "@/entities/schema-changes/ui/result-on-main";
import {
  getMergeCheckTitle,
  getRevisionOnMainText,
  MERGE_CHECK_LOOK,
} from "@/entities/schema-changes/ui/result-on-main.view";
import { RevisionOnMainText } from "@/entities/schema-changes/ui/revision-on-main-text";
import {
  STATUS_TONE_SURFACE,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";
import { SchemaChangeSummaryFrame } from "@/entities/schema-changes/ui/schema-change-summary";
import { SummaryRow } from "@/entities/schema-changes/ui/schema-change-summary-parts";

/** The value of the selection in the URL that selects the merge into the default branch, first in a proposed change. */
export const MERGE_ENTRY_ID = "merge";

interface MergeEntryRowProps {
  /** The schema changes that the merge applies. */
  count: number;
  isSelected: boolean;
  onSelect: () => void;
}

/** The first entry of the history of a proposed change: the merge of its branch into the default branch. */
export function MergeEntryRow({ count, isSelected, onSelect }: MergeEntryRowProps) {
  const resultOnMain = useResultOnMain();
  const main = resultOnMain?.mainBranchName ?? "main";
  const state = getMergeCheckState(resultOnMain?.result ?? null);
  const { icon, tone } = MERGE_CHECK_LOOK[state];

  return (
    <li>
      <button
        type="button"
        aria-current={isSelected || undefined}
        onClick={onSelect}
        className={classNames(
          focusVisibleStyle,
          "flex w-full items-baseline gap-x-2 rounded-md px-2 py-2 text-left text-sm transition-colors duration-150 ease-out hover:bg-content-strong",
          isSelected && "bg-selected hover:bg-selected"
        )}
      >
        <span className="w-14 shrink-0 font-mono text-xs">merge</span>
        <span className="flex min-w-0 flex-col gap-0.5">
          <span>Merge into {main}</span>
          <span className="text-foreground-muted text-xs tabular-nums">
            {pluralize(count, "schema change")}
          </span>
          {resultOnMain && (
            <span
              className={classNames(
                "inline-flex items-center gap-1 text-xs leading-none",
                STATUS_TONE_TEXT[tone]
              )}
            >
              <Icon icon={icon} aria-hidden="true" className="block size-3.5 shrink-0" />
              {state === "CHECK_FAILED"
                ? `Check against ${main} could not finish`
                : getRevisionOnMainText(
                    {
                      state,
                      step: null,
                      failingNodes: resultOnMain.result
                        ? countResultFailingNodes(resultOnMain.result)
                        : 0,
                    },
                    main
                  )}
            </span>
          )}
        </span>
      </button>
    </li>
  );
}

function MergeOrderRow({
  position,
  change,
  branchName,
  onOpen,
}: {
  position: number;
  change: SchemaChangeSummary;
  branchName: string;
  onOpen: () => void;
}) {
  const onMain = useRevisionOnMain(change, branchName);
  const { data: lastMerge } = useGetMergeApplication({ branchName }, { enabled: true });
  const step =
    isMergeAttemptShown(lastMerge) && findRevisionMergeStep(lastMerge, change, branchName);

  return (
    <li className="relative flex gap-3 px-4 py-3 hover:bg-content-strong sm:px-5">
      <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-content-strong font-medium text-foreground-muted text-xs tabular-nums">
        {position}
      </span>
      <div className="flex min-w-0 grow flex-col gap-1.5">
        <div className="flex min-w-0 items-baseline gap-2">
          {change.version !== null && (
            <span className="shrink-0 font-mono text-xs tabular-nums">
              {formatSchemaChangeVersion(change.version)}
            </span>
          )}
          {/* The whole row opens the schema change; the title is its accessible name. */}
          <button
            type="button"
            onClick={onOpen}
            className={classNames(
              focusVisibleStyle,
              "min-w-0 rounded-sm text-left font-medium text-sm after:absolute after:inset-0"
            )}
          >
            {getSchemaChangeTitle(change)}
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {onMain && (
            <RevisionOnMainText
              onMain={onMain}
              mainBranchName={onMain.mainBranchName}
              className="text-xs"
            />
          )}
          <span className="text-foreground-muted text-xs tabular-nums">
            {pluralize(change.operation_count, "operation")}
          </span>
          {step && <AttemptStatusText status={step.status} prefix="Last merge:" />}
        </div>
      </div>
      <Icon
        icon="mdi:chevron-right"
        aria-hidden="true"
        className="size-4 shrink-0 self-center text-foreground-muted"
      />
    </li>
  );
}

/** The schema changes of the branch in the order the merge applies them, read in full, then shown a step at a time. */
function MergeOrder({
  branchName,
  main,
  onOpen,
}: {
  branchName: string;
  main: string;
  onOpen: (schemaChangeId: string) => void;
}) {
  const { data: newestFirst, error, isPending, refetch } = useGetAllSchemaChanges({ branchName });
  const [shownCount, setShownCount] = useState(MERGE_ORDER_SHOWN_STEP);

  if (isPending) {
    return (
      <LoadingIndicator
        message="Loading the schema changes of the merge..."
        className="justify-start"
      />
    );
  }

  if (error) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-danger">
          Could not load the schema changes of the merge: {error.message}
        </span>
        <Button variant="outline" size="xs" onPress={() => refetch()}>
          Try again
        </Button>
      </div>
    );
  }

  const mergeOrder = [...newestFirst].reverse();
  const shown = mergeOrder.slice(0, shownCount);
  const nextCount = Math.min(MERGE_ORDER_SHOWN_STEP, mergeOrder.length - shown.length);

  return (
    <section aria-labelledby="merge-order-title" className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <h2 id="merge-order-title" className="font-semibold text-base">
          {pluralize(mergeOrder.length, "schema change")}, in merge order
        </h2>
        <p className="max-w-prose text-pretty text-foreground-muted text-sm">
          The merge applies them to {main} one after the other, the oldest first, and stops at the
          first one that fails.
        </p>
      </div>
      <ol
        aria-label={`Schema changes of ${branchName}, in merge order`}
        className="flex flex-col divide-y overflow-hidden rounded-lg border bg-content"
      >
        {shown.map((change, index) => (
          <MergeOrderRow
            key={change.id}
            position={index + 1}
            change={change}
            branchName={branchName}
            onOpen={() => onOpen(change.id)}
          />
        ))}
      </ol>
      {nextCount > 0 && (
        <Button
          variant="outline"
          size="xs"
          className="self-start"
          onPress={() => setShownCount((count) => count + MERGE_ORDER_SHOWN_STEP)}
        >
          Show the next {pluralize(nextCount, "schema change")}
        </Button>
      )}
    </section>
  );
}

interface MergeEntryDetailsProps {
  branchName: string;
  isTitleFocused: boolean;
  /** The newer and older buttons of the history. */
  navigation: ReactNode;
  onOpen: (schemaChangeId: string) => void;
}

/**
 * The merge selected in a proposed change: the result of its last check, the last merge that did
 * not change the default branch, and the schema changes in the order the merge applies them.
 */
export function MergeEntryDetails({
  branchName,
  isTitleFocused,
  navigation,
  onOpen,
}: MergeEntryDetailsProps) {
  const resultOnMain = useResultOnMain();
  const main = resultOnMain?.mainBranchName ?? "main";
  const result = resultOnMain?.result ?? null;
  const state = getMergeCheckState(result);
  const { icon, tone } = MERGE_CHECK_LOOK[state];
  const { data: lastMerge } = useGetMergeApplication({ branchName }, { enabled: true });
  const { data: changes = [] } = useGetAllSchemaChanges({ branchName });
  const attempt = isMergeAttemptShown(lastMerge) ? lastMerge : null;

  return (
    // A block, so the scrolling column cannot shrink the cards inside.
    <div className="flex flex-col gap-4">
      <SchemaChangeSummaryFrame
        labelledBy="schema-change-title"
        navigation={navigation}
        header={
          <h2
            id="schema-change-title"
            tabIndex={-1}
            ref={(title) => {
              if (isTitleFocused) title?.focus({ preventScroll: true });
            }}
            className="min-w-0 grow font-semibold text-lg leading-7 outline-none"
          >
            Merge into {main}
          </h2>
        }
        meta={
          <p className="flex min-w-0 items-center gap-1 text-foreground-muted text-xs">
            <span className="shrink-0">From</span>
            <span className="min-w-0 truncate font-mono" title={branchName}>
              {branchName}
            </span>
            <span className="shrink-0">
              into <span className="font-mono">{main}</span>
            </span>
          </p>
        }
      >
        <ul aria-label="Result of the merge" className="flex flex-col divide-y border-t">
          <SummaryRow
            icon={icon}
            iconClassName={STATUS_TONE_TEXT[tone]}
            className={STATUS_TONE_SURFACE[tone]}
          >
            <div className="flex min-w-0 grow basis-72 flex-col gap-0.5">
              <span className={classNames("font-semibold", STATUS_TONE_TEXT[tone])}>
                {getMergeCheckTitle(state, result, main)}
                {state === "PASSES" &&
                  attempt &&
                  isCheckedAfterAttempt(result?.calculated_at, attempt) &&
                  ` · checked again after the last merge ${getMergeAttemptEnding(attempt.status)}`}
              </span>
              {result?.refusals.map((refusal) => (
                <span key={refusal} className="break-words">
                  {refusal}
                </span>
              ))}
              {result && (
                <CheckTime result={result} branchName={branchName} mainBranchName={main} />
              )}
            </div>
          </SummaryRow>
        </ul>
      </SchemaChangeSummaryFrame>

      {attempt && (
        <section
          aria-labelledby="merge-attempt-title"
          className="flex flex-col gap-3 rounded-lg border bg-content p-4 sm:p-5"
        >
          <div className="flex flex-col gap-1">
            <h2 id="merge-attempt-title" className="font-semibold text-base">
              The last merge into {main}
            </h2>
            <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <AttemptStatusText status={attempt.status} className="text-sm">
                {getMergeAttemptSentence(attempt, main)}
              </AttemptStatusText>
              <EndedAt date={attempt.updated_at} />
            </span>
          </div>
          <MergeAttemptDetails
            application={attempt}
            branchName={branchName}
            changes={changes}
            onOpen={onOpen}
          />
        </section>
      )}

      <MergeOrder branchName={branchName} main={main} onOpen={onOpen} />
    </div>
  );
}
