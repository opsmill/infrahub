import { Cell, Pie, PieChart, Tooltip, type TooltipContentProps } from "recharts";
import type { NameType, ValueType } from "recharts/types/component/DefaultTooltipContent";

import { Col, Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import {
  CATEGORIES,
  failedCountOf,
  hasPassed,
  isValidatorRunning,
  VALIDATOR_KINDS,
  type ValidatorItem,
} from "@/entities/diff/domain/model/check";

import { GuardedButton, RunningIcon } from "./checks-actions";
import {
  type BannerTone,
  bannerText,
  formatCount,
  KIND_LABELS,
  plural,
  sumOf,
} from "./checks-text";
import type { useCheckActions } from "./use-check-actions";

type Slice = { name: string; value: number; word?: string; className?: string };

const EMPTY = "Empty";

const pieData = (validators: ValidatorItem[]): Slice[] => {
  const count = (fn: (v: ValidatorItem) => boolean) => validators.filter(fn).length;
  const success = count(hasPassed);
  const running = count(isValidatorRunning);
  const failure = validators.length - success - running;
  if (validators.length === 0) return [{ name: EMPTY, value: 1 }];
  return [
    { name: "Success", word: "passed", value: success, className: "text-success-strong" },
    { name: "In progress", word: "running", value: running, className: "text-warning-strong" },
    { name: "Failure", word: "failed", value: failure, className: "text-danger-strong" },
  ].filter((slice) => slice.value > 0);
};

/** Text equivalent of a chart, for screen readers: "Artifact checks: 1 passed, 2 failed". */
const pieLabel = (type: string, data: Slice[]) => {
  const parts = data.filter((d) => d.word).map((d) => `${d.value} ${d.word}`);
  return `${type} checks: ${parts.length > 0 ? parts.join(", ") : "none"}`;
};

const renderTooltip = ({ payload }: TooltipContentProps<ValueType, NameType>) => {
  const data = payload?.[0];
  if (!data || data.name === EMPTY) return null;
  return (
    <div className="z-50 rounded-md bg-surface p-2 text-xs">
      {data.name}: {data.value}
    </div>
  );
};

/** One image per check type with a text equivalent, and no keyboard stop, because the chart has no action. */
function ChecksPie({ data, label }: { data: Slice[]; label: string }) {
  return (
    <div role="img" aria-label={label} className="relative">
      <PieChart width={100} height={60} accessibilityLayer={false}>
        <Pie
          data={data}
          dataKey="value"
          outerRadius={30}
          innerRadius={20}
          startAngle={90}
          endAngle={-270}
          rootTabIndex={-1}
        >
          {data.map((entry) => (
            <Cell
              key={entry.name}
              className={
                entry.className
                  ? classNames("fill-current stroke-current", entry.className)
                  : "fill-surface stroke-none"
              }
            />
          ))}
        </Pie>
        <Tooltip content={renderTooltip} />
      </PieChart>
    </div>
  );
}

export function ChecksPies({ validators }: { validators: ValidatorItem[] }) {
  return (
    <Row className="m-4 flex-wrap justify-center gap-0">
      {VALIDATOR_KINDS.map((kind) => {
        const data = pieData(validators.filter((v) => v.__typename === kind));
        return (
          <Col key={kind} className="items-center gap-0 p-2">
            <ChecksPie data={data} label={pieLabel(KIND_LABELS[kind], data)} />
            <span aria-hidden="true" className="text-xs">
              {KIND_LABELS[kind]}
            </span>
          </Col>
        );
      })}
    </Row>
  );
}

function BannerIcon({ tone }: { tone: BannerTone }) {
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

export function ChecksSummary({
  validators,
  actions,
}: {
  validators: ValidatorItem[];
  actions: ReturnType<typeof useCheckActions>;
}) {
  const { summary, tracker, blocked } = actions;
  const totalFailed = sumOf(validators, failedCountOf);
  const waitingCount = totalFailed - summary.retryableCount;
  const retryingCount = sumOf(tracker.retries, (retry) => retry.checkCount);
  const retryingText =
    retryingCount > 0 ? `Retrying ${plural(retryingCount, "check", "checks")}…` : undefined;
  const failedByCategory = CATEGORIES.map((category) => ({
    label: category.label,
    count: sumOf(
      validators.filter((v) => category.kinds.includes(v.__typename)),
      failedCountOf
    ),
  })).filter((group) => group.count > 0);
  const banner = bannerText({
    checkCount: validators.length,
    failedByCategory,
    retryingCount,
    waitingCount,
    isStarting: actions.isRequestPending || validators.some(actions.isStarting),
    isRunning: validators.some(isValidatorRunning),
    blocked,
  });

  return (
    <Row className="mx-4 mb-3 flex-wrap gap-x-4 gap-y-2 rounded-md bg-content px-4 py-3">
      <Row className="min-w-72 flex-1 gap-3">
        <BannerIcon tone={banner.tone} />
        {/* Two lines tall in every state, so the list does not move while checks are retried. */}
        <Col className="min-h-10 justify-center gap-0">
          <p className="font-semibold tabular-nums">{banner.headline}</p>
          {banner.details && (
            <p className="text-foreground-muted text-xs tabular-nums">{banner.details}</p>
          )}
        </Col>
      </Row>
      {(totalFailed > 0 || retryingText) && (
        <GuardedButton
          variant="outline"
          size="sm"
          className="min-w-40"
          reason={summary.retryReason}
          isPending={summary.isRetryPending}
          aria-label={
            summary.retryableCount > 0
              ? `Retry ${plural(summary.retryableCount, "failed check", "failed checks")}`
              : undefined
          }
          onPress={summary.retry}
        >
          {summary.retryableCount === 0 && retryingText ? (
            <>
              <RunningIcon />
              Retrying…
            </>
          ) : (
            <>
              <Icon icon="mdi:reload" />
              Retry {formatCount(summary.retryableCount || totalFailed)} failed
            </>
          )}
        </GuardedButton>
      )}
      <GuardedButton
        variant="primary"
        size="sm"
        reason={summary.runAllReason}
        isPending={summary.isRunAllPending}
        aria-label="Run all checks again"
        onPress={summary.runAll}
      >
        <Icon icon="mdi:play" />
        Run all
      </GuardedButton>
    </Row>
  );
}
