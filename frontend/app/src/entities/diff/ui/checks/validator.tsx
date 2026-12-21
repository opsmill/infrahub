import { HOVER_REVEAL_AREA, HoverReveal } from "@/shared/components/display/hover-reveal";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import { failedCountOf, hasPassed, isValidatorRunning } from "@/entities/diff/domain/rules/check";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";

import { ActionsMenu, FOCUS_RING, type ScopeAction, StateIcon } from "./checks-actions";
import { nameOf } from "./checks-text";

interface ValidatorStateIconProps {
  validator: ValidatorItem;
  isStarting: boolean;
}

export function ValidatorStateIcon({ validator, isStarting }: ValidatorStateIconProps) {
  if (isStarting || isValidatorRunning(validator)) return <StateIcon tone="running" />;
  return <StateIcon tone={hasPassed(validator) ? "passed" : "failed"} />;
}

interface RowStatusProps {
  running: boolean;
  isStarting: boolean;
  failed: number;
  passed: boolean;
}

function RowStatus({ running, isStarting, failed, passed }: RowStatusProps) {
  if (running) return <span className="shrink-0 text-foreground-muted text-xs">Running</span>;
  if (isStarting) return <span className="shrink-0 text-foreground-muted text-xs">Starting…</span>;
  // Only the icon shows these states, so a screen reader announces them in text.
  if (failed === 0) return <span className="sr-only">{passed ? " Passed" : " Failed to run"}</span>;
  return (
    <Badge variant="red" className="shrink-0 tabular-nums">
      {formatNumberDisplay(failed)}
      <span className="sr-only"> failed</span>
    </Badge>
  );
}

interface ValidatorListItemProps {
  validator: ValidatorItem;
  /** A run was requested and the backend has not queued it yet. */
  isStarting: boolean;
  selected: boolean;
  onSelect: () => void;
  actions: ScopeAction[];
}

export function ValidatorListItem({
  validator,
  isStarting,
  selected,
  onSelect,
  actions,
}: ValidatorListItemProps) {
  const failed = failedCountOf(validator);
  const running = isValidatorRunning(validator);
  const name = nameOf(validator);
  return (
    <CheckListItem
      name={name}
      selected={selected}
      onSelect={onSelect}
      actions={actions}
      icon={<ValidatorStateIcon validator={validator} isStarting={isStarting} />}
      status={
        <RowStatus
          running={running}
          isStarting={isStarting}
          failed={failed}
          passed={hasPassed(validator)}
        />
      }
    />
  );
}

interface CheckListItemProps {
  name: string;
  selected: boolean;
  onSelect: () => void;
  actions?: ScopeAction[];
  icon: React.ReactNode;
  status: React.ReactNode;
}
export function CheckListItem({
  name,
  selected,
  onSelect,
  actions,
  icon,
  status,
}: CheckListItemProps) {
  return (
    <li
      className={classNames(
        HOVER_REVEAL_AREA,
        "flex min-w-0 items-center rounded-md pr-1",
        selected
          ? "bg-active-surface text-active"
          : "focus-within:bg-content-strong hover:bg-content-strong"
      )}
    >
      <button
        type="button"
        aria-current={selected ? "true" : undefined}
        onClick={onSelect}
        className={classNames(
          "flex min-h-10 min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-2 text-left",
          FOCUS_RING
        )}
      >
        {icon}
        <span className="min-w-0 flex-1 truncate font-medium" title={name}>
          {name}
        </span>
        {status}
      </button>
      {actions && (
        <HoverReveal showOnTouch={selected}>
          <ActionsMenu actions={actions} label={`Actions for ${name}`} />
        </HoverReveal>
      )}
    </li>
  );
}
