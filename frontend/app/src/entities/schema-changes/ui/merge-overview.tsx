import { Spinner } from "@infrahub/ui";
import type React from "react";

import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import { MergeSteps } from "@/entities/schema-changes/ui/merge-steps";
import { STATUS_TONE_TEXT, type StatusTone } from "@/entities/schema-changes/ui/schema-change.view";

interface MergeOverviewProps extends React.ComponentProps<typeof MergeSteps> {
  verdict: React.ReactNode;
  notices?: React.ReactNode;
  outcomes: React.ReactNode;
  children?: React.ReactNode;
}

export function MergeOverview({
  verdict,
  notices,
  outcomes,
  children,
  ...steps
}: MergeOverviewProps) {
  return (
    <section
      aria-label={`Merge into ${steps.mainBranchName}`}
      className="flex flex-col gap-3 px-4 pb-4"
    >
      {verdict}
      <div
        className={classNames(
          "grid min-w-0 items-start gap-3",
          notices && "lg:grid-cols-2 lg:gap-8"
        )}
      >
        {notices}
        <section className="flex flex-col gap-1">
          <h3 className="font-medium text-sm">
            Branch schema operations by outcome on {steps.mainBranchName}
          </h3>
          {outcomes}
        </section>
      </div>
      <MergeSteps {...steps} />
      {children}
    </section>
  );
}

const VERDICT_SURFACE: Record<StatusTone, string> = {
  success: "bg-success-surface text-success",
  danger: "bg-danger-surface text-danger",
  warning: "bg-warning-surface text-warning",
  info: "bg-info-surface text-info",
  muted: "bg-content-strong text-foreground-muted",
};

// The darker warning token keeps the title at 4.5:1 on the page in both themes.
const VERDICT_TEXT: Record<StatusTone, string> = { ...STATUS_TONE_TEXT, warning: "text-warning" };

const NOTICE_ICON: Record<StatusTone, string> = { ...STATUS_TONE_TEXT, warning: "text-warning" };

interface VerdictProps {
  tone: StatusTone;
  icon: string;
  isBusy: boolean;
  title: string;
  reason: React.ReactNode;
  aside: React.ReactNode;
}

/** The verdict of the band: its icon on a tinted disc, the title in its tone, one line on why, and the actions. */
export function MergeVerdict({ tone, icon, isBusy, title, reason, aside }: VerdictProps) {
  return (
    <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
      <div className="flex min-w-0 grow basis-80 items-start gap-3">
        <span
          aria-hidden="true"
          className={classNames(
            "flex size-8 shrink-0 items-center justify-center rounded-full",
            VERDICT_SURFACE[tone]
          )}
        >
          {isBusy ? <Spinner className="size-4" /> : <Icon icon={icon} className="size-5" />}
        </span>
        <div className={classNames("flex min-w-0 flex-col gap-0.5", !reason && "pt-1")}>
          <p
            className={classNames(
              "text-balance font-semibold text-base leading-6",
              VERDICT_TEXT[tone]
            )}
          >
            {title}
          </p>
          {reason && <div className="text-pretty text-foreground-muted text-sm">{reason}</div>}
        </div>
      </div>
      <div className="ml-auto flex items-center gap-3 pt-1">{aside}</div>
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

/** One look for every notice of the band: a quiet surface with no border, its tone on the icon only. */
export function MergeBandNotice({ tone, icon, text, role }: Omit<MergeNotice, "key">) {
  return (
    <li
      role={role}
      className="flex w-fit max-w-full items-start gap-2 rounded-md bg-content-muted px-3 py-1.5 text-sm"
    >
      <Icon
        icon={icon}
        aria-hidden="true"
        className={classNames("mt-0.5 size-4 shrink-0", NOTICE_ICON[tone])}
      />
      <span className="min-w-0 max-w-prose text-pretty break-words">{text}</span>
    </li>
  );
}
