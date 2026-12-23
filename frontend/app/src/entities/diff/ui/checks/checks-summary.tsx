import { Cell, Pie, PieChart, Tooltip, type TooltipContentProps } from "recharts";
import type { NameType, ValueType } from "recharts/types/component/DefaultTooltipContent";
import { sumBy } from "remeda";

import { Col, Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import { CATEGORIES, KIND_LABELS, VALIDATOR_KINDS } from "@/entities/diff/domain/model/check";
import {
  categoryOf,
  failedCountOf,
  hasFailedToRun,
  hasPassed,
  isValidatorRunning,
} from "@/entities/diff/domain/rules/check";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";

import { GuardedButton, RunningIcon, StateIcon } from "./checks-actions";
import { bannerText, plural, runLabelOf } from "./checks-text";
import type { SchemaCheck } from "./pre-merge-summary";
import type { useCheckActions } from "./use-check-actions";

type Slice = { name: string; value: number; word?: string; className?: string };

const EMPTY = "Empty";

const pieData = (validators: ValidatorItem[]): Slice[] => {
  if (validators.length === 0) return [{ name: EMPTY, value: 1 }];
  const count = (fn: (v: ValidatorItem) => boolean) => validators.filter(fn).length;
  const success = count(hasPassed);
  const running = count(isValidatorRunning);
  const failure = validators.length - success - running;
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

interface ChecksPieProps {
  data: Slice[];
  label: string;
}

/** One image per check type with a text equivalent, and no keyboard stop, because the chart has no action. */
function ChecksPie({ data, label }: ChecksPieProps) {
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

interface ChecksPiesProps {
  schema: SchemaCheck | null;
  validators: ValidatorItem[];
}

export function ChecksPies({ validators, schema }: ChecksPiesProps) {
  return (
    <Row className="m-4 flex-wrap justify-center gap-0">
      {schema && (
        <Col className="items-center gap-0 p-2">
          <ChecksPie
            label={`Schema checks: ${schema.label}`}
            data={[
              {
                name: schema.label,
                value: 1,
                className: {
                  failed: "text-danger-strong",
                  passed: "text-success-strong",
                  running: "text-warning-strong",
                  none: "text-foreground-muted",
                }[schema.tone],
              },
            ]}
          />
          <span aria-hidden="true" className="text-xs">
            Schema
          </span>
        </Col>
      )}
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

interface ChecksSummaryProps extends ChecksPiesProps {
  actions: ReturnType<typeof useCheckActions>;
}

export function ChecksSummary({ validators, actions, schema }: ChecksSummaryProps) {
  const { summary, tracker, blocked } = actions;
  const retryingCount = sumBy(tracker.started, (run) => run.checkCount);
  const failedByCategory = CATEGORIES.map((category) => ({
    label: category.label,
    count:
      sumBy(
        validators.filter((v) => categoryOf(v.__typename) === category),
        failedCountOf
      ) + Number(category.id === "system" && schema?.tone === "failed"),
  })).filter((group) => group.count > 0);
  const banner = bannerText({
    hasValidators: validators.length > 0 || !!schema,
    checkCount: sumBy(validators, (v) => v.checks.count) + Number(schema?.tone === "passed"),
    schemaStatus: schema?.tone === "none" ? schema.label : undefined,
    failedByCategory,
    failedToRunLabels: validators.filter(hasFailedToRun).map(runLabelOf),
    retryingCount,
    waitingCount: summary.failedArtifactCount - summary.retryableCount,
    isStarting: tracker.hasUnstarted,
    isRunning: validators.some(isValidatorRunning) || schema?.tone === "running",
    blocked,
  });

  return (
    <Row className="mx-4 mb-3 flex-wrap gap-x-4 gap-y-2 rounded-md bg-content px-4 py-3">
      <Row className="min-w-72 flex-1 gap-3">
        <StateIcon tone={banner.tone} />
        {/* Two lines tall in every state, so the list does not move while checks are retried. */}
        <Col className="min-h-10 justify-center gap-0">
          <p className="font-semibold tabular-nums">{banner.headline}</p>
          {banner.details && (
            <p className="text-foreground-muted text-xs tabular-nums">{banner.details}</p>
          )}
        </Col>
      </Row>
      {(summary.failedArtifactCount > 0 || retryingCount > 0) && (
        <GuardedButton
          variant="outline"
          size="sm"
          className="min-w-40"
          reason={summary.retryReason}
          tooltip={summary.retryDescription}
          isPending={summary.isRetryPending}
          aria-label={
            summary.retryableCount > 0
              ? `Retry ${plural(summary.retryableCount, "failed artifact", "failed artifacts")}`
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
              {summary.retryLabel}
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
