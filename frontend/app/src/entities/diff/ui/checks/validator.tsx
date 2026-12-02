import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

import { isValidatorRunning, VALIDATION_CONCLUSIONS } from "@/entities/diff/domain/model/check";

import {
  ActionsMenu,
  FOCUS_RING,
  INERT_ON_TOUCH,
  REVEAL_BASE,
  REVEAL_ITEM,
  RunningIcon,
  type ScopeAction,
  SHOWN_ON_TOUCH,
  SHOWN_WHILE_OPEN,
} from "./checks-actions";
import { failedCountOf, formatCount, nameOf, type ValidatorItem } from "./checks-model";

export function ValidatorStateIcon({ validator }: { validator: ValidatorItem }) {
  if (isValidatorRunning(validator)) return <RunningIcon />;
  return validator.conclusion?.value === VALIDATION_CONCLUSIONS.SUCCESS ? (
    <Icon icon="mdi:check-circle-outline" className="shrink-0 text-base text-success-strong" />
  ) : (
    <Icon icon="mdi:warning" className="shrink-0 text-base text-danger-strong" />
  );
}

export function ValidatorListItem({
  validator,
  selected,
  onSelect,
  actions,
}: {
  validator: ValidatorItem;
  selected: boolean;
  onSelect: () => void;
  actions: ScopeAction[];
}) {
  const failed = failedCountOf(validator);
  const running = isValidatorRunning(validator);
  const name = nameOf(validator);
  return (
    <li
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
        <ValidatorStateIcon validator={validator} />
        <span className="min-w-0 flex-1 truncate font-medium" title={name}>
          {name}
        </span>
        {running ? (
          <span className="shrink-0 text-foreground-muted text-xs">Running</span>
        ) : (
          failed > 0 && (
            <Badge variant="red" className="shrink-0 tabular-nums">
              {formatCount(failed)}
              <span className="sr-only"> failed</span>
            </Badge>
          )
        )}
      </button>
      <div
        className={classNames(
          "shrink-0",
          REVEAL_BASE,
          REVEAL_ITEM,
          SHOWN_WHILE_OPEN,
          selected ? SHOWN_ON_TOUCH : INERT_ON_TOUCH
        )}
      >
        <ActionsMenu actions={actions} label={`Actions for ${name}`} />
      </div>
    </li>
  );
}
