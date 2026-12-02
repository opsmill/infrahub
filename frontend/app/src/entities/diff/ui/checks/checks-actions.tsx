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

export type ScopeAction = {
  key: "retry" | "run";
  label: string;
  /** What the action runs, when the label alone does not say it. */
  description?: string;
  /** Why the action is unavailable; shown in place of the description. */
  reason?: string;
  onPress: () => void;
};

/**
 * A row's menu fades in over 100 ms on hover, because the pointer crosses rows tens of times a day; keyboard focus
 * shows it at once, and its space stays reserved, so nothing moves.
 */
export const REVEAL_BASE =
  "opacity-0 transition-opacity duration-100 ease-out motion-reduce:transition-none";
export const REVEAL_ITEM =
  "group-hover/item:opacity-100 group-focus-within/item:opacity-100 group-focus-within/item:duration-0";
export const REVEAL_CARD =
  "group-hover/card:opacity-100 group-focus-within/card:opacity-100 group-focus-within/card:duration-0";
/** The pointer leaves the row to reach the open menu, so the trigger stays visible while its menu is open. */
export const SHOWN_WHILE_OPEN = "has-[[aria-expanded=true]]:opacity-100";
/** Without a pointer that hovers, hidden menus stay visible. */
export const SHOWN_ON_TOUCH = "[@media(hover:none)]:opacity-100";
/** A hidden trigger must not open a menu on a tap. */
export const INERT_ON_TOUCH = "[@media(hover:none)]:pointer-events-none";
/** Small icon buttons get a 40 px hit area. */
export const HIT_AREA = "before:absolute before:-inset-1.5";
export const FOCUS_RING =
  "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring-halo";
export const TEXT_LINK = `relative rounded-sm text-accent hover:underline before:absolute before:-inset-y-2 ${FOCUS_RING}`;

/** The spinner's own text says "Loading...", so it is hidden and the caller names the state. */
export function RunningIcon() {
  return (
    <span aria-hidden="true" className="flex shrink-0">
      <Spinner className="size-4" />
    </span>
  );
}

/** The tooltip is always mounted and stays silent without a reason, so a button that becomes disabled keeps focus. */
export function GuardedButton({ reason, onPress, ...props }: ButtonProps & { reason?: string }) {
  return (
    <Tooltip message={reason}>
      <Button {...props} isDisabledAndFocusable={!!reason} onPress={reason ? undefined : onPress} />
    </Tooltip>
  );
}

/** "Run all" and "Retry failed" in one menu, the same in every place of the list and the detail. */
export function ActionsMenu({ actions, label }: { actions: ScopeAction[]; label: string }) {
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
