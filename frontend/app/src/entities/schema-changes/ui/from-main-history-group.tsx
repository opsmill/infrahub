import React from "react";

import { SchemaChangeStepStatus } from "@/shared/api/graphql/generated/types";
import { CountBadge } from "@/shared/components/display/count-badge";
import { Icon } from "@/shared/components/display/icon";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import type { BeforeMergeStep } from "@/entities/schema-changes/domain/model/before-merge-result";
import { isStepChecked } from "@/entities/schema-changes/domain/rules/before-merge-result";
import { formatSchemaChangeVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { Explanation } from "@/entities/schema-changes/ui/explanation";
import {
  getPreMergeRevisionLabel,
  getStatusLook,
  plural,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";

/** "The merge runs it on the objects that this branch created or changed, …", for a schema change of the default branch or for several. */
export function getMainChangeRunText(here: string, isSeveral: boolean): string {
  return `The merge runs ${isSeveral ? "them" : "it"} on the objects that ${here} created or changed, before ${here}'s own schema revisions.`;
}

function MainChangeRow({
  step,
  isSelected,
  onSelect,
}: {
  step: BeforeMergeStep;
  isSelected: boolean;
  onSelect: (schemaChangeId: string) => void;
}) {
  const ref = React.useRef<HTMLButtonElement>(null);
  const change = step.schema_change;
  const { icon, tone } = getStatusLook(step.status);

  React.useEffect(() => {
    if (isSelected) ref.current?.scrollIntoView({ block: "nearest" });
  }, [isSelected]);

  const content = (
    <>
      <span className="w-14 shrink-0 pt-px font-mono text-xs tabular-nums">
        {change?.version != null && formatSchemaChangeVersion(change.version)}
      </span>
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className="line-clamp-2 wrap-anywhere">{step.summary}</span>
        <span className="flex flex-wrap items-center gap-x-2 text-xs">
          <span className={classNames("inline-flex items-center gap-1", STATUS_TONE_TEXT[tone])}>
            <Icon icon={icon} aria-hidden="true" />
            {getPreMergeRevisionLabel(step.status)}
          </span>
          {isStepChecked(step) && (
            <span className="text-foreground-muted tabular-nums">
              {formatNumberDisplay(step.migrations.count)}{" "}
              {plural(step.migrations.count, "migration")}
            </span>
          )}
        </span>
      </span>
    </>
  );
  const rowClassName = "flex w-full gap-x-2 rounded-md px-2 py-2 text-left text-sm";

  // A schema change that no longer exists keeps its step, which has nothing left to open.
  if (!change) return <div className={rowClassName}>{content}</div>;

  return (
    <button
      ref={ref}
      type="button"
      aria-current={isSelected || undefined}
      onClick={() => onSelect(change.id)}
      className={classNames(
        focusVisibleStyle,
        rowClassName,
        "transition-colors duration-150 ease-out hover:bg-info-surface/40 motion-reduce:transition-none",
        isSelected && "bg-selected hover:bg-selected"
      )}
    >
      {content}
    </button>
  );
}

interface FromMainHistoryGroupProps {
  /** The steps of the check that run a schema change of the default branch on the branch, in the order of the merge. */
  steps: BeforeMergeStep[];
  historical: boolean;
  mainBranchName: string;
  /** "this branch", or "the branch" where the view belongs to a proposed change. */
  here: string;
  selectedId: string | null;
  onSelect: (schemaChangeId: string) => void;
}

/**
 * At the top of the history, folded: the schema changes of the default branch that are not in the
 * branch yet, which the merge runs first on the objects of the branch. Selecting one from the band
 * opens the group, and the reader can fold it again.
 */
export function FromMainHistoryGroup({
  steps,
  historical,
  mainBranchName,
  here,
  selectedId,
  onSelect,
}: FromMainHistoryGroupProps) {
  const isSelectionInGroup = steps.some((step) => step.schema_change?.id === selectedId);
  const [isOpen, setIsOpen] = React.useState(isSelectionInGroup);
  const [lastSelectedId, setLastSelectedId] = React.useState(selectedId);
  const listId = React.useId();
  if (selectedId !== lastSelectedId) {
    setLastSelectedId(selectedId);
    if (isSelectionInGroup) setIsOpen(true);
  }
  if (steps.length === 0) return null;

  const isRefused = steps.some(({ status }) => status === SchemaChangeStepStatus.CONFLICT);

  return (
    <section
      aria-label={
        historical
          ? `From ${mainBranchName} at the last check`
          : `From ${mainBranchName}, not in ${here} yet`
      }
      className="mx-2 mt-2 rounded-md border bg-info-surface/30"
    >
      <h3>
        <button
          type="button"
          aria-expanded={isOpen}
          aria-controls={listId}
          onClick={() => setIsOpen(!isOpen)}
          className={classNames(
            focusVisibleStyle,
            "flex min-h-10 w-full touch-manipulation items-center gap-2 rounded-md px-2 py-2 text-left text-sm transition-colors duration-150 ease-out hover:bg-info-surface/40 motion-reduce:transition-none"
          )}
        >
          <Icon
            icon="mdi:chevron-right"
            aria-hidden="true"
            className={classNames(
              "mt-0.5 size-4 shrink-0 self-start text-foreground-muted transition-transform duration-150 ease-out motion-reduce:transition-none",
              isOpen && "rotate-90"
            )}
          />
          <span className="flex min-w-0 grow flex-col">
            <span className="font-medium">From {mainBranchName}</span>
            <span className="text-xs text-foreground-muted">
              {historical ? "At the last check" : `Not in ${here} yet`}
            </span>
          </span>
          {isRefused && (
            <Icon
              icon="mdi:close-circle-outline"
              aria-label="A schema revision is in conflict"
              className="size-4 shrink-0 text-danger"
            />
          )}
          <CountBadge count={steps.length} variant="pill" />
        </button>
      </h3>
      {isOpen && (
        <div id={listId} className="flex flex-col gap-1 px-2 pb-2">
          <p className="px-2 text-xs text-foreground-muted">
            {historical ? (
              "Check again to see which schema revisions still apply."
            ) : (
              <>
                Run first, on {here}'s objects{" "}
                <Explanation label="When these run">{getMainChangeRunText(here, true)}</Explanation>
              </>
            )}
          </p>
          <ol className="flex flex-col gap-0.5">
            {steps.map((step) => (
              <li key={step.id}>
                <MainChangeRow
                  step={step}
                  isSelected={!!step.schema_change && step.schema_change.id === selectedId}
                  onSelect={onSelect}
                />
              </li>
            ))}
          </ol>
        </div>
      )}
    </section>
  );
}
