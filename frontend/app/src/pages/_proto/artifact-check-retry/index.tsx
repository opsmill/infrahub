// PROTOTYPE design-jam artifact-check-retry
// Route /_proto/artifact-check-retry: every direction and revision of the retry actions in the Checks view, behind the design-jam history panel.

import { type CSSProperties, useLayoutEffect, useRef, useState } from "react";

import { useTitle } from "@/shared/hooks/useTitle";

import { DesignHistory, type Knob, type KnobValue, type Variant } from "./design-history-panel";
import { FailuresFirstRev01 } from "./failures-first/rev-01";
import { FailuresFirstRev02 } from "./failures-first/rev-02";
import { FailuresFirstRev03 } from "./failures-first/rev-03";
import type { DatasetName } from "./fixtures-v1";
import { DATASETS, type DatasetName as DatasetNameV4 } from "./fixtures-v4";
import { InlineRev01 } from "./inline/rev-01";
import { InlineRev02 } from "./inline/rev-02";
import { InlineRev03 } from "./inline/rev-03";
import { InlineRev04 } from "./inline/rev-04";
import { InlineRev05 } from "./inline/rev-05";
import { InlineRev06 } from "./inline/rev-06";
import { LOAD_STATES, type LoadState } from "./review-parts-v1";
import { SplitRev01 } from "./split/rev-01";
import { SplitRev02 } from "./split/rev-02";
import { SplitRev03 } from "./split/rev-03";
import { ROW_ACTIONS, type RowActions, SplitRev04 } from "./split/rev-04";
import { SplitRev05 } from "./split/rev-05";
import { SplitRev06 } from "./split/rev-06";
import { SplitRev07 } from "./split/rev-07";
import { SplitRev08 } from "./split/rev-08";
import { TodayRev01 } from "./today/rev-01";
import { OUTCOMES, type Outcome } from "./use-simulated-checks-v1";

const SLUG = "artifact-check-retry";
const PR_URL: string | undefined = undefined;
const REV_1_DATE = "2026-11-27";
const REV_2_DATE = "2026-11-27";
const REV_3_DATE = "2026-11-27";
const REV_4_DATE = "2026-11-27";
const REVIEW_DATE = "2026-12-01";
const SPLIT_REV_4_DATE = "2026-12-02";
/** Rev 1 of "Failures first" had a knob for this; rev 2 has no use for it, so it is fixed at its default. */
const FAILURES_PER_DEFINITION = 5;

const SHARED_KNOBS: Knob[] = [
  // Revisions before the review of 2026-12-01 show the worst case for the two load states, and revisions before
  // split rev 4 show it for "Only system checks".
  {
    key: "dataset",
    label: "Data",
    type: "select",
    options: [...DATASETS, ...LOAD_STATES],
    value: DATASETS[0],
  },
  {
    key: "outcome",
    label: "After a retry",
    type: "select",
    options: [...OUTCOMES],
    value: OUTCOMES[0],
  },
  {
    key: "tabBadge",
    label: "Checks tab badge",
    type: "select",
    options: ["Validators (today)", "Failed artifacts"],
    value: "Validators (today)",
  },
];

const dataset = (k: Record<string, KnobValue>) => k.dataset as DatasetName;
const screen = (k: Record<string, KnobValue>) => k.dataset as DatasetName | LoadState;
type Rev7Screen = DatasetNameV4 | LoadState;
const outcome = (k: Record<string, KnobValue>) => k.outcome as Outcome;

const VARIANTS: Variant[] = [
  {
    id: "inline",
    label: "At every level",
    bet: "Each action sits on what it acts on: the page, a definition row, a check card. Today's layout stays; actions are added in place.",
    revisions: [
      {
        rev: 1,
        note: "Actions on the summary, each definition row and each failed check",
        date: REV_1_DATE,
        render: (k) => (
          <InlineRev01 dataset={dataset(k)} outcome={outcome(k)} tabBadge={k.tabBadge as string} />
        ),
      },
      {
        rev: 2,
        note: "Render again on any artifact, render all per definition, run one check type again",
        date: REV_2_DATE,
        render: (k) => (
          <InlineRev02 dataset={dataset(k)} outcome={outcome(k)} tabBadge={k.tabBadge as string} />
        ),
      },
      {
        rev: 3,
        note: "Same two actions at every scope: Retry failed and Run again, for all check types",
        date: REV_3_DATE,
        render: (k) => (
          <InlineRev03 dataset={dataset(k)} outcome={outcome(k)} tabBadge={k.tabBadge as string} />
        ),
      },
      {
        rev: 4,
        note: "Phase 1: retry failed artifacts only, with what #11724 ships (rev 3 is phase 2)",
        date: REV_4_DATE,
        render: (k) => (
          <InlineRev04 dataset={dataset(k)} outcome={outcome(k)} tabBadge={k.tabBadge as string} />
        ),
      },
      {
        rev: 5,
        note: "Phase 1 after the review: retry button stays in place, retry state and results in the summary, type beside each name, loading and error states",
        date: REVIEW_DATE,
        render: (k) => (
          <InlineRev05 dataset={screen(k)} outcome={outcome(k)} tabBadge={k.tabBadge as string} />
        ),
      },
      {
        rev: 6,
        note: "Phase 2 after the review: rev 3 with the fixes of rev 5",
        date: REVIEW_DATE,
        render: (k) => (
          <InlineRev06 dataset={screen(k)} outcome={outcome(k)} tabBadge={k.tabBadge as string} />
        ),
      },
    ],
  },
  {
    id: "failures-first",
    label: "Failures first",
    bet: "The summary above today's list names every definition with failures and holds its retry, so failures are found without opening rows.",
    revisions: [
      {
        rev: 1,
        note: "Failed artifacts panel, grouped by definition, above the full list",
        date: REV_1_DATE,
        render: (k) => (
          <FailuresFirstRev01
            dataset={dataset(k)}
            outcome={outcome(k)}
            tabBadge={k.tabBadge as string}
            perGroup={FAILURES_PER_DEFINITION}
          />
        ),
      },
      {
        rev: 2,
        note: "Simpler: today's list kept, failed definitions listed in the summary",
        date: REV_2_DATE,
        render: (k) => (
          <FailuresFirstRev02
            dataset={dataset(k)}
            outcome={outcome(k)}
            tabBadge={k.tabBadge as string}
          />
        ),
      },
      {
        rev: 3,
        note: "Rev 2 with the fixes from the review of the lead direction (rev 5)",
        date: REVIEW_DATE,
        render: (k) => (
          <FailuresFirstRev03
            dataset={screen(k)}
            outcome={outcome(k)}
            tabBadge={k.tabBadge as string}
          />
        ),
      },
    ],
  },
  {
    id: "split",
    label: "List and detail",
    bet: "Validators in a list beside the selected one's checks, as CI tools lay out jobs, with the same summary, actions and cards as today.",
    knobs: [
      {
        key: "listWidth",
        label: "List width (px)",
        type: "range",
        min: 240,
        max: 440,
        step: 8,
        value: 320,
      },
      {
        key: "rowActions",
        label: "Actions of a row (rev 4)",
        type: "select",
        options: [...ROW_ACTIONS],
        value: ROW_ACTIONS[0],
      },
    ],
    revisions: [
      {
        rev: 1,
        note: "List of validators, detail pane with a failed filter",
        date: REV_1_DATE,
        render: (k) => (
          <SplitRev01
            dataset={dataset(k)}
            outcome={outcome(k)}
            tabBadge={k.tabBadge as string}
            listWidth={k.listWidth as number}
          />
        ),
      },
      {
        rev: 2,
        note: "Simpler: today's cards and actions, no filter, summary on top",
        date: REV_2_DATE,
        render: (k) => (
          <SplitRev02
            dataset={dataset(k)}
            outcome={outcome(k)}
            tabBadge={k.tabBadge as string}
            listWidth={k.listWidth as number}
          />
        ),
      },
      {
        rev: 3,
        note: "Rev 2 with the fixes from the review of the lead direction (rev 5)",
        date: REVIEW_DATE,
        render: (k) => (
          <SplitRev03
            dataset={screen(k)}
            outcome={outcome(k)}
            tabBadge={k.tabBadge as string}
            listWidth={k.listWidth as number}
          />
        ),
      },
      {
        rev: 4,
        note: "List grouped by category, Run all and Retry failed at every scope, failures of every check type in the summary, tab renamed CI Pipeline",
        date: SPLIT_REV_4_DATE,
        render: (k) => (
          <SplitRev04
            dataset={screen(k)}
            outcome={outcome(k)}
            tabBadge={k.tabBadge as string}
            listWidth={k.listWidth as number}
            rowActions={k.rowActions as RowActions}
          />
        ),
      },
      {
        rev: 5,
        note: "Run all and Retry failed in one menu: next to each category title, on hover on each row, next to the detail title",
        date: SPLIT_REV_4_DATE,
        render: (k) => (
          <SplitRev05
            dataset={screen(k)}
            outcome={outcome(k)}
            tabBadge={k.tabBadge as string}
            listWidth={k.listWidth as number}
          />
        ),
      },
      {
        rev: 6,
        note: "Rev 5 with a Retry button on each failed check of the detail panel again; Run again on a passed check on hover",
        date: SPLIT_REV_4_DATE,
        render: (k) => (
          <SplitRev06
            dataset={screen(k)}
            outcome={outcome(k)}
            tabBadge={k.tabBadge as string}
            listWidth={k.listWidth as number}
          />
        ),
      },
      {
        rev: 7,
        note: "Rev 6 with Show all under a category of more than 5 rows; failed and running rows first",
        date: SPLIT_REV_4_DATE,
        render: (k) => (
          <SplitRev07
            dataset={screen(k) as Rev7Screen}
            outcome={outcome(k)}
            tabBadge={k.tabBadge as string}
            listWidth={k.listWidth as number}
          />
        ),
      },
      {
        rev: 8,
        note: "Rev 7 with the fixes of the phase 4 review; only the actions #11724 supports",
        date: SPLIT_REV_4_DATE,
        render: (k) => (
          <SplitRev08
            dataset={screen(k) as Rev7Screen}
            outcome={outcome(k)}
            listWidth={k.listWidth as number}
          />
        ),
      },
    ],
  },
  {
    id: "today",
    label: "Today",
    bet: "Reference: the Checks view as it ships, with the same data. Only Retry all and a hover-only retry per check kind.",
    revisions: [
      {
        rev: 1,
        note: "Today's view with worst-case data",
        date: REV_1_DATE,
        render: (k) => <TodayRev01 dataset={dataset(k)} outcome={outcome(k)} />,
      },
    ],
  },
];

export function Component() {
  useTitle("Prototype: artifact check retry");
  const ref = useRef<HTMLDivElement>(null);
  const [frame, setFrame] = useState<CSSProperties>();

  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    const measure = () => {
      const r = element.getBoundingClientRect();
      setFrame({
        top: r.top,
        left: r.left,
        width: r.width,
        height: r.height,
        right: "auto",
        bottom: "auto",
      });
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    window.addEventListener("resize", measure);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, []);

  return (
    <div ref={ref} className="min-h-0 flex-1">
      {frame && (
        <DesignHistory
          slug={SLUG}
          variants={VARIANTS}
          knobs={SHARED_KNOBS}
          frame={frame}
          prUrl={PR_URL}
        />
      )}
    </div>
  );
}
