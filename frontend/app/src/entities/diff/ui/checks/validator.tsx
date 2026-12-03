import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

import {
  failedCountOf,
  hasPassed,
  isValidatorRunning,
  type ValidatorItem,
} from "@/entities/diff/domain/model/check";

import {
  ActionsMenu,
  FOCUS_RING,
  HoverReveal,
  RunningIcon,
  type ScopeAction,
} from "./checks-actions";
import { formatCount, nameOf } from "./checks-text";

export function ValidatorStateIcon({
  validator,
  isStarting,
}: {
  validator: ValidatorItem;
  isStarting: boolean;
}) {
  if (isStarting || isValidatorRunning(validator)) return <RunningIcon />;
  if (hasPassed(validator)) {
    return (
      <Icon icon="mdi:check-circle-outline" className="shrink-0 text-base text-success-strong" />
    );
  }
  return <Icon icon="mdi:warning" className="shrink-0 text-base text-danger-strong" />;
}

export function ValidatorListItem({
  validator,
  isStarting,
  selected,
  onSelect,
  actions,
}: {
  validator: ValidatorItem;
  /** A run was requested and the backend has not queued it yet. */
  isStarting: boolean;
  selected: boolean;
  onSelect: () => void;
  actions: ScopeAction[];
}) {
  const failed = failedCountOf(validator);
  const name = nameOf(validator);
  return (
    <li
      data-testid={`validator-${validator.id}`}
      className={classNames(
        "group/item flex min-w-0 items-center rounded-md pr-1",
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
        <ValidatorStateIcon validator={validator} isStarting={isStarting} />
        <span className="min-w-0 flex-1 truncate font-medium" title={name}>
          {name}
        </span>
        {isValidatorRunning(validator) || isStarting ? (
          <span className="shrink-0 text-foreground-muted text-xs">
            {isValidatorRunning(validator) ? "Running" : "Starting…"}
          </span>
        ) : (
          failed > 0 && (
            <Badge variant="red" className="shrink-0 tabular-nums">
              {formatCount(failed)}
              <span className="sr-only"> failed</span>
            </Badge>
          )
        )}
      </button>
      <HoverReveal group="item" showOnTouch={selected}>
        <ActionsMenu actions={actions} label={`Actions for ${name}`} />
      </HoverReveal>
    </li>
  );
}
