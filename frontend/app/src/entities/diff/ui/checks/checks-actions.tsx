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
import type React from "react";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import type { StateTone } from "./checks-text";

export type ScopeAction = {
  key: "retry" | "run";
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

/** Tailwind reads class names from the source, so each group's reveal classes are written out in full. */
const REVEAL_BY_GROUP = {
  item: "group-hover/item:opacity-100 group-focus-within/item:opacity-100 group-focus-within/item:duration-0",
  card: "group-hover/card:opacity-100 group-focus-within/card:opacity-100 group-focus-within/card:duration-0",
};

/** The fade is short because the pointer crosses rows tens of times a day, and it stays while a menu is open. */
export function HoverReveal({
  group,
  showOnTouch,
  isShown = false,
  children,
}: {
  group: keyof typeof REVEAL_BY_GROUP;
  showOnTouch: boolean;
  isShown?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div
      className={classNames(
        "shrink-0 transition-opacity duration-100 ease-out motion-reduce:transition-none",
        isShown ? "opacity-100" : "opacity-0",
        "has-[[aria-expanded=true]]:opacity-100",
        REVEAL_BY_GROUP[group],
        showOnTouch
          ? "[@media(hover:none)]:opacity-100"
          : "[@media(hover:none)]:pointer-events-none"
      )}
    >
      {children}
    </div>
  );
}

/** The spinner's own text says "Loading...", so it is hidden and the caller names the state. */
export function RunningIcon() {
  return (
    <span aria-hidden="true" className="flex shrink-0">
      <Spinner className="size-4" />
    </span>
  );
}

export function StateIcon({ tone }: { tone: StateTone }) {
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

/** The tooltip is always mounted, so a button that becomes disabled keeps focus. */
export function GuardedButton({
  reason,
  tooltip,
  onPress,
  ...props
}: ButtonProps & { reason?: string; tooltip?: string }) {
  return (
    <Tooltip message={reason ?? tooltip}>
      <Button {...props} isDisabledAndFocusable={!!reason} onPress={reason ? undefined : onPress} />
    </Tooltip>
  );
}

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

/** A failed refresh keeps the last results on screen, so the page says they can be out of date. */
export function RefreshFailedNotice({
  message,
  isRefreshing,
  onRefresh,
}: {
  message: string;
  isRefreshing: boolean;
  onRefresh: () => void;
}) {
  return (
    <Row
      role="alert"
      className="items-center justify-between gap-3 rounded-md bg-content px-3 py-2"
    >
      <p className="text-foreground-muted">{message}</p>
      <Button variant="outline" size="sm" isPending={isRefreshing} onPress={onRefresh}>
        Refresh
      </Button>
    </Row>
  );
}
