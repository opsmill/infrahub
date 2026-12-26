import React from "react";
import { Link } from "react-router";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { useFormatDate } from "@/shared/context/date-preferences-context";
import { classNames } from "@/shared/utils/common";
import { isUuid } from "@/shared/utils/is-uuid";

import type {
  SchemaChangeHistoryItem,
  SchemaChangeSummary,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  getSchemaChangeDate,
  getSchemaChangeTitle,
  getSchemaChangeVersionLabel,
} from "@/entities/schema-changes/domain/rules/schema-change-history";
import { useSchemaChangeLink } from "@/entities/schema-changes/ui/hooks/use-schema-change-link";
import { RevisionOnMainText } from "@/entities/schema-changes/ui/revision-on-main-text";
import { getStatusLook } from "@/entities/schema-changes/ui/schema-change.view";
import { useSchemaChangesBranchName } from "@/entities/schema-changes/ui/schema-changes-branch";

interface SchemaChangeHistoryListProps {
  changes: SchemaChangeHistoryItem[];
  selectedId: string;
  onSelect: (schemaChangeId: string) => void;
  /** How many schema changes the merge applies, when each row says its place in the merge; the oldest is first. */
  mergeCount?: number;
}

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

// Some pool errors repeat the same ID twice before the reason. Keep the full error in the details.
function getErrorPreview(error: string) {
  return error.replace(/ \[([^\]]+)\] \(\1\)/g, (label, id: string) => (isUuid(id) ? "" : label));
}

function FailedAttemptLink({
  change,
  selected,
  className,
}: {
  change: SchemaChangeHistoryItem;
  selected: boolean;
  className: string;
}) {
  const branchName = useSchemaChangesBranchName();
  const link = useSchemaChangeLink(change.id, branchName);

  return (
    <Link to={link} aria-current={selected || undefined} className={className}>
      <span className="flex h-5 w-14 shrink-0 items-center self-start text-danger">
        <Icon icon={getStatusLook(change.status).icon} aria-hidden="true" className="size-4" />
      </span>
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className="wrap-anywhere line-clamp-3 text-danger">
          <span className="font-medium">Failed attempt</span> · {getSchemaChangeTitle(change)}
        </span>
        {change.load_error && (
          <span className="wrap-anywhere line-clamp-3 text-xs">
            {getErrorPreview(change.load_error)}
          </span>
        )}
        <ChangeDate change={change} />
      </span>
    </Link>
  );
}

export function SchemaChangeHistoryList({
  changes,
  selectedId,
  onSelect,
  mergeCount,
}: SchemaChangeHistoryListProps) {
  const selectedRef = React.useRef<HTMLLIElement>(null);
  const isSelectedListed = changes.some((change) => change.id === selectedId);

  // The selection can change from outside the list, or reach a row of a page that loads later.
  React.useEffect(() => {
    if (isSelectedListed) selectedRef.current?.scrollIntoView({ block: "nearest" });
  }, [selectedId, isSelectedListed]);

  return (
    <ol className="flex flex-col gap-0.5 p-2">
      {changes.map((change, index) => {
        const isSelected = change.id === selectedId;
        const className = classNames(
          focusVisibleStyle,
          "flex w-full items-baseline gap-x-2 rounded-md p-2 text-left text-sm transition-colors duration-150 ease-out hover:bg-content-strong",
          isSelected && "bg-selected hover:bg-selected"
        );
        return (
          <li key={change.id} ref={isSelected ? selectedRef : undefined}>
            {change.status === SchemaChangeStatus.FAILED ? (
              <FailedAttemptLink change={change} selected={isSelected} className={className} />
            ) : (
              <button
                type="button"
                aria-current={isSelected || undefined}
                onClick={() => onSelect(change.id)}
                className={className}
              >
                <span className="w-14 shrink-0 font-mono text-xs tabular-nums">
                  {getSchemaChangeVersionLabel(change)}
                </span>
                <span className="flex min-w-0 flex-col gap-0.5">
                  <span className="line-clamp-2">{getSchemaChangeTitle(change)}</span>
                  <ChangeDate change={change} />
                  {mergeCount !== undefined && (
                    <span className="text-foreground-muted text-xs tabular-nums">
                      {mergeCount - index} of {mergeCount} in the merge
                    </span>
                  )}
                  {change.status === SchemaChangeStatus.APPLIED && (
                    <RevisionOnMainText change={change} />
                  )}
                </span>
              </button>
            )}
          </li>
        );
      })}
    </ol>
  );
}
