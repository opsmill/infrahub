import type React from "react";

import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

export function plural(count: number, word: string): string {
  return count === 1 ? word : `${word}s`;
}

/** A value the reader looks for first, such as a branch name, set apart from the sentence. */
export function Highlight({ children }: { children: React.ReactNode }) {
  return (
    <span className="wrap-anywhere rounded bg-content-strong px-1 py-0.5 font-medium font-mono text-foreground text-xs">
      {children}
    </span>
  );
}

export function Count({ count, word }: { count: number; word: string }) {
  return (
    <span>
      <span className="font-semibold text-foreground tabular-nums">
        {formatNumberDisplay(count)}
      </span>{" "}
      {plural(count, word)}
    </span>
  );
}

/** A link to a part of the page below, which scrolls to it and moves the focus there. */
export function JumpLink({
  targetId,
  className,
  children,
}: {
  targetId: string;
  className?: string;
  children: React.ReactNode;
}) {
  const jump = (event: React.MouseEvent<HTMLAnchorElement>) => {
    const target = document.getElementById(targetId);
    if (!target) return;
    event.preventDefault();
    target.scrollIntoView({ block: "start" });
    target.focus({ preventScroll: true });
  };

  return (
    <a href={`#${targetId}`} onClick={jump} className={className}>
      {children}
    </a>
  );
}

export function SummaryRow({
  id,
  icon,
  iconClassName,
  className,
  children,
}: {
  /** Makes the row a target that a link of the summary scrolls to and focuses. */
  id?: string;
  icon: string;
  iconClassName?: string;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <li
      id={id}
      tabIndex={id ? -1 : undefined}
      className={classNames(
        "flex gap-3 px-4 py-2.5 text-sm outline-none sm:px-5",
        id && "scroll-mt-4",
        className
      )}
    >
      <Icon
        icon={icon}
        aria-hidden="true"
        className={classNames("mt-0.5 size-4 shrink-0 text-foreground-muted", iconClassName)}
      />
      <div className="flex min-w-0 grow flex-wrap items-center gap-x-3 gap-y-1 text-pretty">
        {children}
      </div>
    </li>
  );
}
