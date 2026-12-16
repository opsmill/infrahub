import type React from "react";

import { classNames } from "@/shared/utils/common";

/** The class of the element whose hover, or focus inside it, reveals each `HoverReveal` it contains. */
export const HOVER_REVEAL_AREA = "group/reveal";

export interface HoverRevealProps {
  /** On a screen without hover, true keeps the content shown and false keeps it hidden and ignores taps. */
  showOnTouch: boolean;
  /** Shows the content without a hover, as for an action that needs attention. */
  isShown?: boolean;
  children: React.ReactNode;
}

/** The fade is short because the pointer crosses rows tens of times a day, and it stays while a menu is open. */
export function HoverReveal({ showOnTouch, isShown = false, children }: HoverRevealProps) {
  return (
    <div
      className={classNames(
        "shrink-0 transition-opacity duration-100 ease-out motion-reduce:transition-none",
        isShown ? "opacity-100" : "opacity-0",
        "has-[[aria-expanded=true]]:opacity-100",
        "group-focus-within/reveal:opacity-100 group-focus-within/reveal:duration-0 group-hover/reveal:opacity-100",
        showOnTouch
          ? "[@media(hover:none)]:opacity-100"
          : "[@media(hover:none)]:pointer-events-none"
      )}
    >
      {children}
    </div>
  );
}
