import {
  Button,
  type ButtonProps,
  Menu,
  MenuItem,
  MenuTrigger,
  Popover,
  Spinner,
  Tooltip,
} from "@infrahub/ui";

import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import type { StateTone } from "./checks-text";

export type ScopeAction = {
  key: "retry" | "run" | "rerun";
  label: string;
  /** What the action runs, when the label alone does not say it. */
  description?: string;
  /** Why the action is unavailable; shown in place of the description. */
  reason?: string;
  onPress: () => void;
};

/** Desktop pointers need a 40 px target, larger than the icon button itself. */
export const HIT_AREA = "before:absolute before:-inset-1.5";
export const FOCUS_RING =
  "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring-halo";
export const TEXT_LINK = classNames(
  "relative rounded-sm text-accent before:absolute before:-inset-y-2 hover:underline",
  FOCUS_RING
);

/** The spinner's own text says "Loading...", so it is hidden and the caller names the state. */
export function RunningIcon() {
  return (
    <span aria-hidden="true" className="flex shrink-0">
      <Spinner className="size-4" />
    </span>
  );
}

interface StateIconProps {
  tone: StateTone;
}

export function StateIcon({ tone }: StateIconProps) {
  if (tone === "running") return <RunningIcon />;
  if (tone === "failed") {
    return <Icon icon="mdi:warning" className="shrink-0 text-base text-danger-strong" />;
  }
  if (tone === "passed") {
    return (
      <Icon icon="mdi:check-circle-outline" className="shrink-0 text-base text-success-strong" />
    );
  }
  return (
    <Icon icon="mdi:information-outline" className="shrink-0 text-base text-foreground-muted" />
  );
}

interface GuardedButtonProps extends ButtonProps {
  reason?: string;
  tooltip?: string;
}

/** The tooltip is always mounted, so a button that becomes disabled keeps focus. */
export function GuardedButton({ reason, tooltip, onPress, ...props }: GuardedButtonProps) {
  return (
    <Tooltip message={reason ?? tooltip}>
      <Button {...props} isDisabledAndFocusable={!!reason} onPress={reason ? undefined : onPress} />
    </Tooltip>
  );
}

interface ActionsMenuProps {
  actions: ScopeAction[];
  label: string;
}

export function ActionsMenu({ actions, label }: ActionsMenuProps) {
  return (
    <MenuTrigger>
      <Button size="xs" shape="square" variant="ghost" className={HIT_AREA} aria-label={label}>
        <Icon icon="mdi:dots-vertical" />
      </Button>
      <Popover placement="bottom end">
        <Menu
          disabledKeys={actions.filter((a) => a.reason).map((a) => a.key)}
          onAction={(key) => actions.find((a) => a.key === key)?.onPress()}
        >
          {actions.map((a) => (
            <MenuItem key={a.key} id={a.key} textValue={a.label}>
              <span className="flex flex-col">
                <span className="tabular-nums">{a.label}</span>
                {(a.reason ?? a.description) && (
                  <span className="max-w-64 text-foreground-muted text-xs">
                    {a.reason ?? a.description}
                  </span>
                )}
              </span>
            </MenuItem>
          ))}
        </Menu>
      </Popover>
    </MenuTrigger>
  );
}
