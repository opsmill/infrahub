import { Popover, PopoverDialog, PopoverTrigger, Tooltip } from "@infrahub/ui";
import type React from "react";
import { Button as AriaButton } from "react-aria-components";

import { Icon } from "@/shared/components/display/icon";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

/** A "?" at the end of a line that opens its secondary explanation, so the line keeps one idea. */
export function Explanation({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <PopoverTrigger>
      <AriaButton
        aria-label={label}
        className={classNames(
          focusVisibleStyle,
          // The pseudo-element widens the 16-pixel icon to a 40-pixel target.
          "relative inline-flex size-4 cursor-pointer items-center justify-center rounded-full align-middle text-foreground-muted transition-colors duration-150 ease-out before:absolute before:-inset-3 hover:text-foreground motion-reduce:transition-none"
        )}
      >
        <Icon icon="mdi:help-circle-outline" aria-hidden="true" className="size-4" />
      </AriaButton>
      <Popover placement="bottom start" className="max-w-xs">
        <PopoverDialog aria-label={label} className="text-pretty p-3 text-foreground text-sm">
          {children}
        </PopoverDialog>
      </Popover>
    </PopoverTrigger>
  );
}

/** The longest branch name that shows in full; a longer one is cut in its middle. */
export const BRANCH_NAME_SHOWN_MAX = 32;

/** A branch name cut in its middle when long, since its start and its end both tell branches apart; the full name in a tooltip. */
export function BranchNameText({ name }: { name: string }) {
  if (name.length <= BRANCH_NAME_SHOWN_MAX) return name;
  const half = Math.floor((BRANCH_NAME_SHOWN_MAX - 1) / 2);
  return (
    <Tooltip message={name}>
      <AriaButton className={classNames(focusVisibleStyle, "cursor-default rounded-sm")}>
        <span aria-hidden="true">{`${name.slice(0, half)}…${name.slice(-half)}`}</span>
        <span className="sr-only">{name}</span>
      </AriaButton>
    </Tooltip>
  );
}
