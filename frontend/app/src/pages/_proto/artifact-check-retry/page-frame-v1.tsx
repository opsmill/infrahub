// PROTOTYPE design-jam artifact-check-retry
// Frozen after rev 1: a static copy of the proposed change header and tab bar, so each direction is judged at its real width.

import type { ReactNode } from "react";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import Content from "@/shared/components/layout/content";
import { Badge } from "@/shared/components/ui/badge";

import { PROPOSED_CHANGE } from "./fixtures-v1";

const TABS: { label: string; count?: number }[] = [
  { label: "Overview" },
  { label: "Data", count: 312 },
  { label: "Files", count: 14 },
  { label: "Artifacts", count: 1970 },
  { label: "Schema", count: 0 },
];

const tabClass =
  "inline-flex h-11 items-center gap-2 truncate border-transparent border-b-2 px-3 py-2 font-medium text-foreground-muted text-sm";

export function PageFrame({
  checksBadge,
  children,
}: {
  /** What the Checks tab shows next to its label. */
  checksBadge: ReactNode;
  children: ReactNode;
}) {
  return (
    <Content.Card className="flex h-full flex-col overflow-hidden">
      <Content.CardTitle
        title={PROPOSED_CHANGE.name}
        description={
          <div className="inline-flex items-center gap-1 text-xs">
            <span className="font-semibold text-custom-blue-green">{PROPOSED_CHANGE.author}</span>
            wants to merge
            <Badge variant="blue">
              <Icon icon="mdi:layers-triple" className="mr-1" />
              {PROPOSED_CHANGE.sourceBranch}
            </Badge>
            into
            <Badge variant="green" className="items-center">
              <Icon icon="mdi:layers-triple" className="mr-1" />
              {PROPOSED_CHANGE.destinationBranch}
            </Badge>
          </div>
        }
      />
      <nav aria-label="Tabs" className="shrink-0 border-b">
        <Row className="items-end gap-4 overflow-x-auto px-4">
          {TABS.map((tab) => (
            <span key={tab.label} className={tabClass}>
              {tab.label}
              {tab.count !== undefined && (
                <Badge className="rounded-full font-medium text-foreground-muted tabular-nums">
                  {new Intl.NumberFormat("en-US").format(tab.count)}
                </Badge>
              )}
            </span>
          ))}
          <span
            className={`${tabClass} border-custom-blue-600! text-custom-blue-600!`}
            aria-current="page"
          >
            Checks
            {checksBadge}
          </span>
          <span className={tabClass}>Tasks</span>
        </Row>
      </nav>
      <div className="min-h-0 flex-1 overflow-auto">{children}</div>
    </Content.Card>
  );
}
