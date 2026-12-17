import { Tooltip } from "@infrahub/ui";
import { useLayoutEffect, useRef, useState } from "react";
import { Button as AriaButton } from "react-aria-components";

import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";
import { pluralize } from "@/shared/utils/string";

import {
  MERGE_OUTCOMES,
  type MergeOutcome,
  type MergeOutcomeCount,
} from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import {
  MERGE_OUTCOME_FILL,
  MERGE_OUTCOME_LABEL,
  MERGE_OUTCOME_TEXT,
} from "@/entities/schema-changes/ui/result-on-main.view";

interface MergeOutcomeBarProps {
  counts: MergeOutcomeCount[];
  mainBranchName: string;
  /** Opens the first schema change that holds an operation with this outcome, at that operation. */
  onSelect: (count: MergeOutcomeCount) => void;
}

function getSectionName(count: MergeOutcomeCount, main: string): string {
  return `${pluralize(count.operations.length, "operation")} ${MERGE_OUTCOME_LABEL[count.outcome]} on ${main}`;
}

function getSectionDetail(count: MergeOutcomeCount): string {
  return [
    count.failingNodes > 0 && pluralize(count.failingNodes, "object"),
    count.migrationCount > 0 && pluralize(count.migrationCount, "migration"),
    pluralize(count.stepCount, "schema change"),
  ]
    .filter(Boolean)
    .join(" · ");
}

/** The outcomes whose words do not fit under their section, measured again whenever the bar resizes. */
function useNarrowOutcomes(key: string) {
  const list = useRef<HTMLUListElement>(null);
  const [narrow, setNarrow] = useState<ReadonlySet<MergeOutcome>>(new Set());

  useLayoutEffect(() => {
    const element = list.current;
    if (!element || !key) return;
    const measure = () => {
      const next = new Set<MergeOutcome>();
      for (const item of element.querySelectorAll<HTMLElement>("li[data-outcome]")) {
        const words = item.querySelector<HTMLElement>("[data-words]");
        if (words && words.offsetWidth > item.clientWidth) {
          const outcome = MERGE_OUTCOMES.find((known) => known === item.dataset.outcome);
          if (outcome) next.add(outcome);
        }
      }
      setNarrow((previous) =>
        previous.size === next.size && [...next].every((outcome) => previous.has(outcome))
          ? previous
          : next
      );
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [key]);

  return { list, narrow };
}

/**
 * One bar across the band: one section per outcome, as wide as its share of the operations and
 * never narrower than a 40-pixel target, named under it in its colour. A section too narrow for its
 * words shows its number, and its tooltip gives the rest.
 */
export function MergeOutcomeBar({ counts, mainBranchName, onSelect }: MergeOutcomeBarProps) {
  const shown = counts.filter(({ operations }) => operations.length > 0);
  const { list, narrow } = useNarrowOutcomes(
    shown.map(({ outcome, operations }) => `${outcome}${operations.length}`).join()
  );

  return (
    <ul
      ref={list}
      aria-label={`Operations of the merge by outcome on ${mainBranchName}`}
      className="flex w-full gap-0.5"
    >
      {shown.map((count) => {
        const words = (
          <>
            <span className="font-semibold tabular-nums">
              {formatNumberDisplay(count.operations.length)}
            </span>{" "}
            {MERGE_OUTCOME_LABEL[count.outcome]}
          </>
        );
        return (
          <li
            key={count.outcome}
            data-outcome={count.outcome}
            style={{ flexGrow: count.operations.length, flexBasis: 0 }}
            className="relative min-w-10"
          >
            <Tooltip
              placement="bottom"
              message={
                <span className="flex flex-col">
                  <span>{getSectionName(count, mainBranchName)}</span>
                  <span className="text-stone-300 tabular-nums">{getSectionDetail(count)}</span>
                </span>
              }
            >
              <AriaButton
                aria-label={getSectionName(count, mainBranchName)}
                onPress={() => onSelect(count)}
                className={classNames(
                  focusVisibleStyle,
                  "flex min-h-10 w-full cursor-pointer touch-manipulation flex-col justify-center gap-1 rounded-sm text-left"
                )}
              >
                <span
                  aria-hidden="true"
                  className={classNames(
                    "block h-2 w-full rounded-full transition-opacity duration-150 ease-out hover:opacity-80 motion-reduce:transition-none",
                    MERGE_OUTCOME_FILL[count.outcome]
                  )}
                />
                <span
                  aria-hidden="true"
                  className={classNames(
                    "block overflow-hidden whitespace-nowrap text-xs",
                    MERGE_OUTCOME_TEXT[count.outcome]
                  )}
                >
                  {narrow.has(count.outcome) ? (
                    <span className="font-semibold tabular-nums">
                      {formatNumberDisplay(count.operations.length)}
                    </span>
                  ) : (
                    words
                  )}
                </span>
              </AriaButton>
            </Tooltip>
            {/* The words at their full width, to know whether they fit under the section. */}
            <span
              data-words
              aria-hidden="true"
              className="pointer-events-none invisible absolute top-0 left-0 whitespace-nowrap text-xs"
            >
              {words}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/** The bar while a check runs: one empty section, because no outcome is known yet. */
export function MergeOutcomeBarChecking() {
  return (
    <div aria-hidden="true" className="flex min-h-10 flex-col justify-center gap-1">
      <span className="block h-2 w-full rounded-full border border-border-strong border-dashed" />
      <span className="block text-foreground-muted text-xs">Counts show once the check ends</span>
    </div>
  );
}
