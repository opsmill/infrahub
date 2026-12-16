import { Popover, PopoverTrigger } from "@infrahub/ui";
import { useAtomValue } from "jotai";
import React from "react";

import { InfoButton } from "@/shared/components/buttons/info-button";
import { Col, Row } from "@/shared/components/container";
import { DateDisplay } from "@/shared/components/display/date-display";
import { HOVER_REVEAL_AREA, HoverReveal } from "@/shared/components/display/hover-reveal";
import { Icon } from "@/shared/components/display/icon";
import { CodeViewer } from "@/shared/components/editor/code/code-viewer";
import { List } from "@/shared/components/table/list";
import { classNames } from "@/shared/utils/common";

import { VALIDATION_CONCLUSIONS } from "@/entities/diff/domain/model/check";
import { isUnresolved } from "@/entities/diff/domain/rules/check";
import type { CheckItem } from "@/entities/diff/domain/use-cases/get-validator-details";
import { DataIntegrityConflicts } from "@/entities/diff/ui/checks/data-integrity-conflicts";
import { SchemaIntegrityConflicts } from "@/entities/diff/ui/checks/schema-integrity-conflicts";
import { schemaKindLabelState } from "@/entities/schema/stores/schemaKindLabel.atom";

import { GuardedButton, HIT_AREA, type ScopeAction, StateIcon, TEXT_LINK } from "./checks-actions";
import { checkNameOf, targetOf } from "./checks-text";
import type { RunState } from "./use-run-tracker";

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

const stateOf = (check: CheckItem, isRunning: boolean, runState?: RunState): CheckState => {
  if (runState) return runState;
  const conclusion = check.conclusion?.value;
  if (isRunning && (!conclusion || conclusion === VALIDATION_CONCLUSIONS.UNKNOWN)) return "running";
  return isUnresolved(check) ? "failed" : "passed";
};

const conflictsOf = (check: CheckItem) =>
  (check.__typename === "CoreDataCheck" || check.__typename === "CoreSchemaCheck") &&
  Array.isArray(check.conflicts?.value)
    ? check.conflicts.value
    : [];

interface CheckCardProps {
  check: CheckItem;
  /** Removed from the name of an artifact check, which the card shows under its artifact already. */
  artifactName?: string;
  isRunning: boolean;
  /** The state of a run requested for this check, which the check's own result does not show yet. */
  runState?: RunState;
  action?: ScopeAction;
}

export function CheckCard({ check, isRunning, runState, action, artifactName }: CheckCardProps) {
  const [showMessage, setShowMessage] = React.useState(false);
  const schemaKindLabel = useAtomValue(schemaKindLabelState);
  const state = stateOf(check, isRunning, runState);
  const name = checkNameOf(check);
  const target = targetOf(check, artifactName);
  const message = check.message?.value;
  const conflicts = conflictsOf(check);
  const createdAt = check.created_at?.value;

  return (
    <Col
      className={classNames(
        HOVER_REVEAL_AREA,
        "min-w-0 gap-1 rounded-md border border-l-4 bg-content-muted p-2",
        BORDER_BY_STATE[state]
      )}
    >
      <Row className="items-start">
        <span className="mt-1.5 flex shrink-0">
          <StateIcon tone={state === "queued" ? "running" : state} />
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
        {action && (
          // One button for both actions keeps keyboard focus on it when a retried check passes.
          <HoverReveal showOnTouch isShown={action.key === "retry"}>
            <GuardedButton
              size="xs"
              shape={action.key === "retry" ? undefined : "square"}
              variant={action.key === "retry" ? "outline" : "ghost"}
              className={action.key === "retry" ? undefined : HIT_AREA}
              reason={action.reason}
              tooltip={action.key === "retry" ? undefined : "Render again"}
              aria-label={action.key === "retry" ? `Retry ${target}` : `Render ${target} again`}
              onPress={action.onPress}
            >
              <Icon icon="mdi:reload" />
              {action.key === "retry" && "Retry"}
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
