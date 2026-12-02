import { Button, Tooltip } from "@infrahub/ui";
import { useState } from "react";

import { Col, Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { CodeViewer } from "@/shared/components/editor/code/code-viewer";
import { classNames } from "@/shared/utils/common";

import { VALIDATION_CONCLUSIONS } from "@/entities/diff/domain/model/check";
import { DataIntegrityConflicts } from "@/entities/diff/ui/checks/data-integrity-conflicts";
import { SchemaIntegrityConflicts } from "@/entities/diff/ui/checks/schema-integrity-conflicts";

import {
  GuardedButton,
  HIT_AREA,
  REVEAL_BASE,
  REVEAL_CARD,
  RunningIcon,
  type ScopeAction,
  SHOWN_ON_TOUCH,
  TEXT_LINK,
} from "./checks-actions";
import { type CheckItem, firstLine, isUnresolved } from "./checks-model";

/** An artifact check is named "<artifact name>: <target>", and the card belongs to the artifact already. */
const targetOf = (check: CheckItem) => {
  const name = check.name?.value ?? check.display_label ?? check.id;
  const separator = name.indexOf(": ");
  return check.__typename === "CoreArtifactCheck" && separator > 0
    ? name.slice(separator + 2)
    : name;
};

export function CheckCard({
  check,
  isValidatorRunning,
  action,
}: {
  check: CheckItem;
  isValidatorRunning: boolean;
  action?: ScopeAction;
}) {
  const [showMessage, setShowMessage] = useState(false);
  const rendering =
    isValidatorRunning &&
    (!check.conclusion?.value || check.conclusion.value === VALIDATION_CONCLUSIONS.UNKNOWN);
  const failed = !rendering && isUnresolved(check);
  const name = check.name?.value ?? check.display_label ?? check.id;
  const target = targetOf(check);
  const message = check.message?.value;
  const conflicts =
    (check.__typename === "CoreDataCheck" || check.__typename === "CoreSchemaCheck") &&
    Array.isArray(check.conflicts?.value)
      ? check.conflicts.value
      : [];

  return (
    <Col
      className={classNames(
        "group/card min-w-0 gap-1 rounded-md border border-l-4 bg-content-muted p-2",
        rendering ? "border-l-warning" : failed ? "border-l-danger" : "border-l-success"
      )}
    >
      <Row className="items-start">
        <span className="mt-1.5 flex shrink-0">
          {rendering ? (
            <RunningIcon />
          ) : failed ? (
            <Icon icon="mdi:warning" className="text-base text-danger-strong" />
          ) : (
            <Icon icon="mdi:check-circle-outline" className="text-base text-success-strong" />
          )}
        </span>
        <span className="wrap-anywhere line-clamp-2 min-w-0 flex-1 py-1" title={name}>
          {target}
        </span>
        {rendering && (
          <span className="shrink-0 py-1.5 text-foreground-muted text-xs">Running…</span>
        )}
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
          <div className={classNames("shrink-0", REVEAL_BASE, REVEAL_CARD, SHOWN_ON_TOUCH)}>
            <Tooltip message={action.reason ?? "Run again"}>
              <Button
                size="xs"
                shape="square"
                variant="ghost"
                className={HIT_AREA}
                isDisabledAndFocusable={!!action.reason}
                aria-label={`Run ${target} again`}
                onPress={action.reason ? undefined : action.onPress}
              >
                <Icon icon="mdi:reload" />
              </Button>
            </Tooltip>
          </div>
        )}
      </Row>
      {message && (
        <div className="min-w-0 pl-6 text-xs">
          <p className="truncate font-mono text-foreground-muted" title={message}>
            {firstLine(message)}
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
