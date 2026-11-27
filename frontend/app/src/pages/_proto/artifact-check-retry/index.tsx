// PROTOTYPE design-jam artifact-check-retry
// Route /_proto/artifact-check-retry: every direction and revision of the retry actions in the Checks view, behind the design-jam history panel.

import { type CSSProperties, useLayoutEffect, useRef, useState } from "react";

import { useTitle } from "@/shared/hooks/useTitle";

import { DesignHistory, type Knob, type KnobValue, type Variant } from "./design-history-panel";
import { FailuresFirstRev01 } from "./failures-first/rev-01";
import { DATASETS, type DatasetName } from "./fixtures-v1";
import { InlineRev01 } from "./inline/rev-01";
import { SplitRev01 } from "./split/rev-01";
import { TodayRev01 } from "./today/rev-01";
import { OUTCOMES, type Outcome } from "./use-simulated-checks-v1";

const SLUG = "artifact-check-retry";
const PR_URL: string | undefined = undefined;
const REV_1_DATE = "2026-11-27";

const SHARED_KNOBS: Knob[] = [
  { key: "dataset", label: "Data", type: "select", options: [...DATASETS], value: DATASETS[0] },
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
const outcome = (k: Record<string, KnobValue>) => k.outcome as Outcome;

const VARIANTS: Variant[] = [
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
  {
    id: "inline",
    label: "At every level",
    bet: "Each retry sits on what it retries: the page, a definition row, a check card. Nothing moves; actions are added in place.",
    revisions: [
      {
        rev: 1,
        note: "Actions on the summary, each definition row and each failed check",
        date: REV_1_DATE,
        render: (k) => (
          <InlineRev01 dataset={dataset(k)} outcome={outcome(k)} tabBadge={k.tabBadge as string} />
        ),
      },
    ],
  },
  {
    id: "failures-first",
    label: "Failures first",
    bet: "One panel above the checks collects every failed artifact by definition; all retries happen there.",
    knobs: [
      {
        key: "perGroup",
        label: "Failures shown per definition",
        type: "range",
        min: 3,
        max: 20,
        step: 1,
        value: 5,
      },
    ],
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
            perGroup={k.perGroup as number}
          />
        ),
      },
    ],
  },
  {
    id: "split",
    label: "List and detail",
    bet: "Validators in a list, the selected one's checks beside it at full height, as CI tools lay out jobs.",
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
