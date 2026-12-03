import { Popover, PopoverTrigger } from "@infrahub/ui";
import { useAtomValue } from "jotai";
import React from "react";

import { InfoButton } from "@/shared/components/buttons/info-button";
import { Col, Row } from "@/shared/components/container";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { CodeViewer } from "@/shared/components/editor/code/code-viewer";
import { List } from "@/shared/components/table/list";
import { classNames } from "@/shared/utils/common";

import {
  type CheckItem,
  isUnresolved,
  VALIDATION_CONCLUSIONS,
} from "@/entities/diff/domain/model/check";
import { DataIntegrityConflicts } from "@/entities/diff/ui/checks/data-integrity-conflicts";
import { SchemaIntegrityConflicts } from "@/entities/diff/ui/checks/schema-integrity-conflicts";
import { schemaKindLabelState } from "@/entities/schema/stores/schemaKindLabel.atom";

import {
  GuardedButton,
  HIT_AREA,
  HoverReveal,
  RunningIcon,
  type ScopeAction,
  TEXT_LINK,
} from "./checks-actions";
import { checkNameOf, targetOf } from "./checks-text";

type CheckState = "queued" | "running" | "failed" | "passed";

const BORDER_BY_STATE: Record<CheckState, string> = {
  queued: "border-l-warning",
  running: "border-l-warning",
  failed: "border-l-danger",
  passed: "border-l-success",
};

const INFO_COLUMNS = [
  { name: "type", label: "Type" },
  { name: "kind", label: "Kind" },
  { name: "origin", label: "Origin" },
];

function CheckStateIcon({ state }: { state: CheckState }) {
  if (state === "queued" || state === "running") return <RunningIcon />;
  if (state === "failed")
    return <Icon icon="mdi:warning" className="text-base text-danger-strong" />;
  return <Icon icon="mdi:check-circle-outline" className="text-base text-success-strong" />;
}

const stateOf = (check: CheckItem, isRunning: boolean, isQueued: boolean): CheckState => {
  if (isQueued) return "queued";
  const conclusion = check.conclusion?.value;
  if (isRunning && (!conclusion || conclusion === VALIDATION_CONCLUSIONS.UNKNOWN)) return "running";
  return isUnresolved(check) ? "failed" : "passed";
};

const conflictsOf = (check: CheckItem) =>
  (check.__typename === "CoreDataCheck" || check.__typename === "CoreSchemaCheck") &&
  Array.isArray(check.conflicts?.value)
    ? check.conflicts.value
    : [];

export function CheckCard({
  check,
  isRunning,
  isQueued,
  action,
}: {
  check: CheckItem;
  isRunning: boolean;
  /** A run was requested for this check and the backend has not queued it yet. */
  isQueued: boolean;
  action?: ScopeAction;
}) {
  const [showMessage, setShowMessage] = React.useState(false);
  const schemaKindLabel = useAtomValue(schemaKindLabelState);
  const state = stateOf(check, isRunning, isQueued);
  const name = checkNameOf(check);
  const target = targetOf(check);
  const message = check.message?.value;
  const conflicts = conflictsOf(check);
  const createdAt = check.created_at?.value;

  return (
    <Col
      className={classNames(
        "group/card min-w-0 gap-1 rounded-md border border-l-4 bg-content-muted p-2",
        BORDER_BY_STATE[state]
      )}
    >
      <Row className="items-start">
        <span className="mt-1.5 flex shrink-0">
          <CheckStateIcon state={state} />
        </span>
        <span className="wrap-anywhere line-clamp-2 min-w-0 flex-1 py-1" title={name}>
          {target}
        </span>
        {(state === "running" || state === "queued") && (
          <span className="shrink-0 py-1.5 text-foreground-muted text-xs">
            {state === "queued" ? "Queued" : "Running…"}
          </span>
        )}
        {createdAt && (
          <span className="shrink-0 py-1.5 text-foreground-muted text-xs">
            <DateDisplay date={createdAt} />
          </span>
        )}
        <PopoverTrigger>
          <InfoButton aria-label={`Details of ${target}`} />
          <Popover>
            <List
              columns={INFO_COLUMNS}
              row={{
                values: {
                  type: schemaKindLabel[check.__typename],
                  kind: check.kind?.value,
                  origin: check.origin?.value,
                },
              }}
            />
          </Popover>
        </PopoverTrigger>
        {action?.key === "retry" && (
          <GuardedButton
            size="xs"
            variant="outline"
            className="shrink-0"
            reason={action.reason}
            aria-label={`Retry ${target}`}
            onPress={action.onPress}
          >
            <Icon icon="mdi:reload" />
            Retry
          </GuardedButton>
        )}
        {action?.key === "run" && (
          <HoverReveal group="card" showOnTouch>
            <GuardedButton
              size="xs"
              shape="square"
              variant="ghost"
              className={HIT_AREA}
              reason={action.reason}
              tooltip="Render again"
              aria-label={`Render ${target} again`}
              onPress={action.onPress}
            >
              <Icon icon="mdi:reload" />
            </GuardedButton>
          </HoverReveal>
        )}
      </Row>
      {message && (
        <div className="min-w-0 pl-6 text-xs">
          <p className="truncate font-mono text-foreground-muted" title={message}>
            {message.split("\n")[0]}
          </p>
          <button
            type="button"
            aria-expanded={showMessage}
            className={TEXT_LINK}
            onClick={() => setShowMessage(!showMessage)}
          >
            {showMessage ? "Hide the full message" : "Show the full message"}
          </button>
          {showMessage && (
            <div className="mt-1">
              <CodeViewer>{message}</CodeViewer>
            </div>
          )}
        </div>
      )}
      {check.__typename === "CoreDataCheck" && conflicts.length > 0 && (
        <DataIntegrityConflicts conflicts={conflicts} />
      )}
      {check.__typename === "CoreSchemaCheck" && conflicts.length > 0 && (
        <SchemaIntegrityConflicts conflicts={conflicts} />
      )}
    </Col>
  );
}
