// PROTOTYPE design-jam artifact-check-retry
// Frozen after the review round of 2026-12-01: parts that rev 5 and rev 6 of "At every level" and rev 3 of the two
// alternatives share. Copy to review-parts-v2.tsx to change them, so those revisions keep what was reviewed.

import { Button, Spinner } from "@infrahub/ui";
import { useEffect, useState } from "react";
import { Cell, Pie, PieChart as RPieChart, Tooltip, type TooltipContentProps } from "recharts";
import type { NameType, ValueType } from "recharts/types/component/DefaultTooltipContent";

import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { classNames } from "@/shared/utils/common";

/** Screen states that the Data knob adds for the revisions of this round. */
export const LOAD_STATES = ["Loading", "Failed to load"] as const;
export type LoadState = (typeof LOAD_STATES)[number];
export const isLoadState = (value: string): value is LoadState =>
  (LOAD_STATES as readonly string[]).includes(value);

/** Rows show the check type beside the name, so the type prefix of a validator label is dropped. */
const TYPE_PREFIX =
  /^(Artifact Validator|Generator Validator|Repository Validator|Generator|Repository|Check): /;
export const bareName = (label: string) => label.replace(TYPE_PREFIX, "");

/** The spinner's own text says "Loading...", so it is hidden and the row says "Running" itself. */
export function RunningIcon() {
  return (
    <span aria-hidden="true" className="flex shrink-0">
      <Spinner className="size-4" />
    </span>
  );
}

type Slice = { name: string; value: number; className?: string };

const SLICE_WORDS: Record<string, string> = {
  Success: "passed",
  "In progress": "running",
  Failure: "failed",
  Queued: "queued",
  Unknown: "unknown",
};

/** Text equivalent of a chart, for screen readers: "Artifact validators: 1 passed, 2 failed". */
export const pieLabel = (type: string, data: Slice[]) => {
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

/** Today's chart without its two keyboard stops, read as one image with a text equivalent. */
export function ChecksPie({ data, label }: { data: Slice[]; label: string }) {
  return (
    <div role="img" aria-label={label} className="relative">
      <RPieChart width={100} height={60} accessibilityLayer={false}>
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
      </RPieChart>
    </div>
  );
}

/** Loading and load-failure states of the Checks tab; "Try again" stands in for refetching the list. */
export function ChecksLoadState({ state, onRetry }: { state: LoadState; onRetry: () => void }) {
  if (state === "Loading") return <LoadingIndicator />;
  return (
    <ErrorScreen
      message={
        <div className="flex flex-col items-center gap-2">
          <p>The checks of this proposed change could not be loaded.</p>
          <Button size="sm" variant="outline" onPress={onRetry}>
            Try again
          </Button>
        </div>
      }
    />
  );
}

/** Shows a load state from the Data knob until "Try again" is pressed. */
export function useLoadState(dataset: string): [LoadState | null, () => void] {
  const [reloaded, setReloaded] = useState(false);
  useEffect(() => setReloaded(false), [dataset]);
  return [!reloaded && isLoadState(dataset) ? dataset : null, () => setReloaded(true)];
}

/**
 * Validators that run because the engineer retried their failures, so the page can say what is retrying
 * and what only waits. The real view needs the same record on the client, because the mutation returns only `ok`.
 */
export function useRetryTracker(validators: { id: string; state: string }[]) {
  const [ids, setIds] = useState<string[]>([]);
  useEffect(() => {
    setIds((current) => {
      const next = current.filter((id) =>
        validators.some((v) => v.id === id && v.state !== "completed")
      );
      return next.length === current.length ? current : next;
    });
  }, [validators]);
  return {
    retryingIds: ids,
    track: (added: string[]) => setIds((current) => [...new Set([...current, ...added])]),
  };
}
