import { Spinner } from "@infrahub/ui";
import type React from "react";

import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import { MergeSteps } from "@/entities/schema-changes/ui/merge-steps";
import {
  STATUS_TONE_SURFACE,
  STATUS_TONE_TEXT,
  type StatusTone,
  WARNING_LOOK,
} from "@/entities/schema-changes/ui/schema-change.view";

interface MergeOverviewProps extends React.ComponentProps<typeof MergeSteps> {
  verdict: React.ReactNode;
  notices?: MergeNotice[];
  children?: React.ReactNode;
}

export function MergeOverview({ verdict, notices, children, ...steps }: MergeOverviewProps) {
  return (
    <section
      aria-label={`Merge into ${steps.mainBranchName}`}
      className="flex flex-col gap-3 px-4 pb-4"
    >
      {verdict}
      {notices && notices.length > 0 && (
        <ul aria-label="Notices" className="flex flex-col gap-1.5">
          {notices.map(({ key, ...notice }) => (
            <MergeBandNotice key={key} {...notice} />
          ))}
        </ul>
      )}
      <MergeSteps {...steps} />
      {children}
    </section>
  );
}

interface VerdictProps {
  tone: StatusTone;
  icon: string;
  isBusy: boolean;
  title: string;
  badge?: React.ReactNode;
  reason: React.ReactNode;
  aside: React.ReactNode;
}

/** The verdict of the band: its icon on a tinted disc, the title in its tone, one line on why, and the actions. */
export function MergeVerdict({ tone, icon, isBusy, title, badge, reason, aside }: VerdictProps) {
  return (
    <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
      <div className={classNames("flex min-w-0 grow items-start gap-3", !badge && "basis-72")}>
        <span
          aria-hidden="true"
          className={classNames(
            "flex size-8 shrink-0 items-center justify-center rounded-full",
            STATUS_TONE_SURFACE[tone],
            STATUS_TONE_TEXT[tone]
          )}
        >
          {isBusy ? (
            <Spinner className="size-4" />
          ) : (
            <Icon
              icon={icon}
              className={classNames("text-xl", icon === WARNING_LOOK.icon && "-translate-y-0.5")}
            />
          )}
        </span>
        <div className="flex min-w-0 flex-col gap-0.5 pt-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <p
              className={classNames(
                "wrap-anywhere text-balance font-semibold text-base tabular-nums leading-6",
                STATUS_TONE_TEXT[tone]
              )}
            >
              {title}
            </p>
            {badge}
          </div>
          {reason && <div className="text-pretty text-foreground-muted text-sm">{reason}</div>}
        </div>
      </div>
      <div className="flex max-w-full flex-wrap items-center gap-x-3 gap-y-2">{aside}</div>
    </div>
  );
}

export interface MergeNotice {
  key: string;
  tone: StatusTone;
  icon: string;
  text: React.ReactNode;
  role?: "status" | "alert";
}

function MergeBandNotice({ tone, icon, text, role }: Omit<MergeNotice, "key">) {
  return (
    <li
      role={role}
      className={classNames(
        "flex min-w-0 items-start gap-2 rounded-lg px-3 py-2 text-sm",
        STATUS_TONE_SURFACE[tone]
      )}
    >
      <Icon
        icon={icon}
        aria-hidden="true"
        className={classNames("mt-0.5 size-4 shrink-0", STATUS_TONE_TEXT[tone])}
      />
      <span className="wrap-anywhere min-w-0 text-pretty">{text}</span>
    </li>
  );
}
