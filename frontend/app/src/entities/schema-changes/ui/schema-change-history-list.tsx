import { useEffect, useRef } from "react";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { useFormatDate } from "@/shared/context/date-preferences-context";
import { classNames } from "@/shared/utils/common";

import type { SchemaChangeSummary } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getSchemaChangeDate,
  getSchemaChangeTitle,
  getSchemaChangeVersionLabel,
} from "@/entities/schema-changes/domain/rules/schema-change-history";
import { getStagedState } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import { useRevisionOnMain } from "@/entities/schema-changes/ui/result-on-main";
import { RevisionOnMainText } from "@/entities/schema-changes/ui/revision-on-main-text";
import {
  STAGED_STATE_LOOK,
  type StatusTone,
} from "@/entities/schema-changes/ui/schema-change.view";
import { useSchemaChangesBranchName } from "@/entities/schema-changes/ui/schema-changes-branch";
import { getStagedStateTitle } from "@/entities/schema-changes/ui/staged-schema-change-summary";

interface SchemaChangeHistoryListProps {
  changes: SchemaChangeSummary[];
  selectedId: string;
  onSelect: (schemaChangeId: string) => void;
  /** How many schema changes the merge applies, when each row says its place in the merge; the oldest is first. */
  mergeCount?: number;
}

function RevisionOnMainLine({ change }: { change: SchemaChangeSummary }) {
  const onMain = useRevisionOnMain(change, useSchemaChangesBranchName());
  if (!onMain) return null;
  return (
    <RevisionOnMainText
      onMain={onMain}
      mainBranchName={onMain.mainBranchName}
      className="text-xs"
    />
  );
}

// Stronger than the tones of the status row, so the small text keeps 4.5:1 on the tint of the staged row once it is selected, in light and dark mode.
const STAGED_LINE_TEXT: Record<StatusTone, string> = {
  success: "text-green-800 dark:text-green-300",
  danger: "text-danger dark:text-rose-300",
  warning: "text-amber-800 dark:text-amber-200",
  info: "text-sky-800 dark:text-sky-300",
  muted: "text-foreground-muted dark:text-stone-300",
};

function ChangeDate({ change }: { change: SchemaChangeSummary }) {
  const { formatDate } = useFormatDate();
  return (
    <time
      dateTime={getSchemaChangeDate(change)}
      className="whitespace-nowrap text-foreground-muted text-xs tabular-nums"
    >
      {formatDate(getSchemaChangeDate(change), "datetime")}
    </time>
  );
}

/** Where the staged schema change stands, in the words of the title of its status row. */
function StagedStateLine({ change }: { change: SchemaChangeSummary }) {
  const branchName = useSchemaChangesBranchName();
  const { data: staged } = useGetStagedSchemaChange({ branchName }, { enabled: true });
  if (staged?.id !== change.id) return <ChangeDate change={change} />;

  const state = getStagedState(staged);
  const { icon, tone } = STAGED_STATE_LOOK[state];
  return (
    <span className={classNames("flex min-w-0 items-center gap-1 text-xs", STAGED_LINE_TEXT[tone])}>
      <Icon icon={icon} aria-hidden="true" className="block size-3.5 shrink-0" />
      <span className="truncate">
        {getStagedStateTitle(state, branchName, staged.applies.at(-1)?.status ?? null)}
      </span>
    </span>
  );
}

export function SchemaChangeHistoryList({
  changes,
  selectedId,
  onSelect,
  mergeCount,
}: SchemaChangeHistoryListProps) {
  const selectedRef = useRef<HTMLButtonElement>(null);
  const isSelectedListed = changes.some((change) => change.id === selectedId);

  // The selection can change from outside the list, or reach a row of a page that loads later.
  useEffect(() => {
    if (isSelectedListed) selectedRef.current?.scrollIntoView({ block: "nearest" });
  }, [selectedId, isSelectedListed]);

  return (
    <ol className="flex flex-col gap-0.5 p-2">
      {changes.map((change, index) => {
        const isSelected = change.id === selectedId;
        const isStaged = change.status === SchemaChangeStatus.STAGED;
        return (
          <li
            key={change.id}
            // The tint sits on the item, so the selected look of the button lays over it.
            className={classNames(
              isStaged &&
                "relative rounded-md bg-info-surface/30 before:absolute before:inset-y-1.5 before:left-0 before:w-0.5 before:rounded-full before:bg-info"
            )}
          >
            <button
              ref={isSelected ? selectedRef : undefined}
              type="button"
              aria-current={isSelected || undefined}
              onClick={() => onSelect(change.id)}
              className={classNames(
                focusVisibleStyle,
                "flex w-full items-baseline gap-x-2 rounded-md px-2 py-2 text-left text-sm transition-colors duration-150 ease-out hover:bg-content-strong",
                isStaged && "hover:bg-info-surface/30",
                isSelected && "bg-selected hover:bg-selected"
              )}
            >
              {isStaged ? (
                <span className="w-14 shrink-0">
                  <Badge variant="blue-outline">Staged</Badge>
                </span>
              ) : (
                <span className="w-14 shrink-0 font-mono text-xs tabular-nums">
                  {getSchemaChangeVersionLabel(change)}
                </span>
              )}
              <span className="flex min-w-0 flex-col gap-0.5">
                <span className="line-clamp-2">{getSchemaChangeTitle(change)}</span>
                {isStaged ? <StagedStateLine change={change} /> : <ChangeDate change={change} />}
                {mergeCount !== undefined && (
                  <span className="text-foreground-muted text-xs tabular-nums">
                    {mergeCount - index} of {mergeCount} in the merge
                  </span>
                )}
                <RevisionOnMainLine change={change} />
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}
