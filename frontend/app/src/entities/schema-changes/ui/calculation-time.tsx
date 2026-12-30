import { Tooltip } from "@infrahub/ui";
import { Button as AriaButton } from "react-aria-components";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { useFormatDate } from "@/shared/context/date-preferences-context";
import { classNames } from "@/shared/utils/common";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import { isImpactPending } from "@/entities/schema-changes/domain/rules/impact-calculation";
import { getMergeCheckNotice } from "@/entities/schema-changes/ui/result-on-main.view";

export function CalculationTime({
  date,
  label,
  notice,
}: {
  date: string;
  label?: string;
  notice?: string | null;
}) {
  const { formatDate } = useFormatDate();
  const timestamp = (
    <time dateTime={date} className="text-xs tabular-nums">
      {label && `${label} `}
      {formatDate(new Date(date), "datetime")}
    </time>
  );
  if (!notice) return <span className="text-foreground-muted">{timestamp}</span>;
  return (
    <Tooltip message={notice}>
      <AriaButton
        className={classNames(
          focusVisibleStyle,
          "inline-flex min-h-7 cursor-help items-center gap-1.5 rounded-md bg-warning-surface px-2 py-1 text-warning"
        )}
      >
        <Icon icon="mdi:clock-alert-outline" aria-hidden="true" className="size-4 shrink-0" />
        {timestamp}
      </AriaButton>
    </Tooltip>
  );
}

export function MergeCheckTime({ result }: { result: BeforeMergeResult }) {
  const label =
    result.status === SchemaChangeImpactStatus.WAITING
      ? "Requested"
      : isImpactPending(result.status)
        ? "Started"
        : "Checked";
  return (
    <CalculationTime
      label={label}
      date={result.calculated_at}
      notice={getMergeCheckNotice(result)}
    />
  );
}
