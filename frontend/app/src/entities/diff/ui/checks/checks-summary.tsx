import { Cell, Pie, PieChart, Tooltip, type TooltipContentProps } from "recharts";
import type { NameType, ValueType } from "recharts/types/component/DefaultTooltipContent";

import { Col, Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import { isValidatorRunning, VALIDATION_CONCLUSIONS } from "@/entities/diff/domain/model/check";

import { GuardedButton, RunningIcon } from "./checks-actions";
import {
  CATEGORIES,
  failedCountOf,
  formatCount,
  KIND_LABELS,
  plural,
  sumOf,
  type ValidatorItem,
  type ValidatorKind,
} from "./checks-model";
import type { useCheckActions } from "./use-check-actions";

type Slice = { name: string; value: number; className?: string };

const SLICE_WORDS: Record<string, string> = {
  Success: "passed",
  "In progress": "running",
  Failure: "failed",
};

const pieData = (validators: ValidatorItem[]): Slice[] => {
  const count = (fn: (v: ValidatorItem) => boolean) => validators.filter(fn).length;
  const success = count(
    (v) => !isValidatorRunning(v) && v.conclusion?.value === VALIDATION_CONCLUSIONS.SUCCESS
  );
  const running = count(isValidatorRunning);
  const failure = count(
    (v) => !isValidatorRunning(v) && v.conclusion?.value !== VALIDATION_CONCLUSIONS.SUCCESS
  );
  if (!success && !running && !failure) return [{ name: "Empty", value: 1 }];
  return [
    { name: "Success", value: success, className: "text-success-strong" },
    { name: "In progress", value: running, className: "text-warning-strong" },
    { name: "Failure", value: failure, className: "text-danger-strong" },
  ].filter((slice) => slice.value > 0);
};

/** Text equivalent of a chart, for screen readers: "Artifact validators: 1 passed, 2 failed". */
const pieLabel = (type: string, data: Slice[]) => {
  const parts = data
    .filter((d) => d.name !== "Empty")
    .map((d) => `${d.value} ${SLICE_WORDS[d.name] ?? d.name.toLowerCase()}`);
  return `${type} validators: ${parts.length > 0 ? parts.join(", ") : "none"}`;
};

const renderTooltip = ({ payload }: TooltipContentProps<ValueType, NameType>) => {
  const data = payload?.[0];
  if (!data || data.name === "Empty") return null;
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

const PIE_KINDS: ValidatorKind[] = [
  "CoreArtifactValidator",
  "CoreDataValidator",
  "CoreSchemaValidator",
  "CoreGeneratorValidator",
  "CoreRepositoryValidator",
  "CoreUserValidator",
];

export function ChecksPies({ validators }: { validators: ValidatorItem[] }) {
  return (
    <Row className="m-4 flex-wrap justify-center gap-0">
      {PIE_KINDS.map((kind) => {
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

export function ChecksSummary({
  validators,
  actions,
}: {
  validators: ValidatorItem[];
  actions: ReturnType<typeof useCheckActions>;
}) {
  const { summary, tracker, signedOut } = actions;
  const totalFailed = sumOf(validators, failedCountOf);
  const waitingCount = totalFailed - summary.retryableCount;
  const retryingCount = sumOf(tracker.retries, (retry) => retry.checkCount);
  const retryingText = `Retrying ${plural(retryingCount, "check", "checks")}…`;
  const failedByCategory = CATEGORIES.map((category) => ({
    label: category.label,
    count: sumOf(
      validators.filter((v) => category.kinds.includes(v.__typename)),
      failedCountOf
    ),
  })).filter((group) => group.count > 0);

  return (
    <Row className="mx-4 mb-3 flex-wrap gap-x-4 gap-y-2 rounded-md bg-content px-4 py-3">
      <div className="min-w-72 flex-1">
        {validators.length === 0 ? (
          <p className="font-semibold">No check has run yet</p>
        ) : totalFailed > 0 ? (
          <p className="font-semibold tabular-nums">
            {plural(totalFailed, "check", "checks")} failed
          </p>
        ) : retryingCount > 0 ? (
          <p className="font-semibold tabular-nums">{retryingText}</p>
        ) : (
          <p className="font-semibold">No check failed</p>
        )}
        {failedByCategory.length > 0 && (
          <p className="text-foreground-muted text-xs tabular-nums">
            {failedByCategory.map((g) => `${g.label}: ${formatCount(g.count)}`).join(" · ")}
          </p>
        )}
        {validators.length > 0 && (
          // One line whose text changes, so the list does not move while the engineer retries checks.
          <p className="min-h-4 text-foreground-muted text-xs tabular-nums">
            {retryingCount > 0 && totalFailed > 0
              ? retryingText
              : waitingCount > 0
                ? `${plural(waitingCount, "failure", "failures")} can be retried when ${waitingCount === 1 ? "its check finishes" : "their checks finish"}.`
                : null}
          </p>
        )}
        {signedOut && <p className="text-foreground-muted text-xs">{signedOut}.</p>}
      </div>
      {(totalFailed > 0 || retryingCount > 0) && (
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
          {summary.retryableCount === 0 && retryingCount > 0 ? (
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
