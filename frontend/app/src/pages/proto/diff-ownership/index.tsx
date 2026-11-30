import { Button, ScrollArea } from "@infrahub/ui";
import { parseAsString, useQueryState } from "nuqs";
import React from "react";
import { createPortal } from "react-dom";
import { ErrorBoundary } from "react-error-boundary";
import { toast } from "react-toastify";

import { Row } from "@/shared/components/container";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import Content from "@/shared/components/layout/content";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Badge } from "@/shared/components/ui/badge";
import { QSP } from "@/shared/config/qsp";

import DiffTree from "@/entities/diff/ui/diff-tree";
import { DIFF_STATUS, type DiffStatus } from "@/entities/diff/ui/node-diff/types";
import { ObjectHelpButton } from "@/entities/nodes/object/ui/object-help-button";
import { PROPOSED_CHANGE_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change";
import {
  DiffSummaryTag,
  DiffSummaryTagGroup,
} from "@/entities/proposed-changes/ui/diff-summary/diff-summary-tag-group";
import { ProposedChangeTab } from "@/entities/proposed-changes/ui/tabs/proposed-change-tab";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { CurrentRows } from "./current";
import { CASES, NODES } from "./data";
import { NodeRows } from "./rows";
import { BASE_BRANCH, DIFF_BRANCH, NodeCard } from "./shared";

const PATH = "/proto/diff-ownership";
const OTHER_TABS = ["Files", "Artifacts", "Schema", "Checks", "Tasks"];

const prototypeOnly = (action: string) =>
  toast(
    <Alert type={ALERT_TYPES.INFO} message={`Prototype only: ${action} does nothing here.`} />,
    {
      toastId: "proto-diff-ownership",
    }
  );

function DiffHeader() {
  const [status, setStatus] = useQueryState(
    QSP.STATUS,
    parseAsString.withOptions({ shallow: false })
  );
  const count = (value: DiffStatus) => NODES.filter((node) => node.status === value).length;
  const toggle = (value: DiffStatus) => setStatus(value === status ? null : value);

  return (
    <header className="flex items-center gap-2 border-b px-4 py-2">
      <DiffSummaryTagGroup selectionMode="single">
        {(["ADDED", "REMOVED", "UPDATED"] as const).map((value) => (
          <DiffSummaryTag
            key={value}
            variant={value === "ADDED" ? "added" : value === "REMOVED" ? "removed" : "updated"}
            count={count(value)}
            isMuted={!!status && status !== value}
            isClosable={status === value}
            onPress={() => toggle(value)}
          />
        ))}
        <DiffSummaryTag
          variant="conflicts"
          count={NODES.filter((node) => node.contains_conflict).length}
          isMuted={!!status && status !== DIFF_STATUS.CONFLICT}
          isClosable={status === DIFF_STATUS.CONFLICT}
          onPress={() => toggle(DIFF_STATUS.CONFLICT)}
        />
      </DiffSummaryTagGroup>
      <span className="ml-auto inline-flex gap-1 text-xs">
        Updated <DateDisplay date="2026-11-30T09:41:00+00:00" />
      </span>
      <Button size="sm" variant="primary" onPress={() => prototypeOnly("Refresh diff")}>
        <Icon icon="mdi:reload" />
        Refresh diff
      </Button>
      <Button size="sm" variant="primary-outline" onPress={() => prototypeOnly("Rebase")}>
        Rebase
      </Button>
    </header>
  );
}

const PICKER_CSS = `
.proto-picker {
  position: fixed;
  bottom: 24px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 2147483647;
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 4px;
  border-radius: 999px;
  background: rgba(10, 10, 10, 0.82);
  -webkit-backdrop-filter: blur(12px) saturate(1.4);
  backdrop-filter: blur(12px) saturate(1.4);
  box-shadow:
    0 0 0 1px rgba(255, 255, 255, 0.08) inset,
    0 8px 24px rgba(0, 0, 0, 0.24),
    0 2px 6px rgba(0, 0, 0, 0.12);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-size: 13px;
  line-height: 1;
  -webkit-font-smoothing: antialiased;
  user-select: none;
  -webkit-user-select: none;
}
.proto-picker-highlight {
  position: absolute;
  top: 4px;
  left: 0;
  height: 28px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.12);
  will-change: transform;
}
.proto-picker[data-ready] .proto-picker-highlight {
  transition:
    transform 250ms cubic-bezier(0.23, 1, 0.32, 1),
    width 250ms cubic-bezier(0.23, 1, 0.32, 1);
}
@media (prefers-reduced-motion: reduce) {
  .proto-picker[data-ready] .proto-picker-highlight { transition: none; }
}
.proto-picker-item {
  position: relative;
  display: flex;
  align-items: center;
  height: 28px;
  padding: 0 12px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: rgba(255, 255, 255, 0.55);
  font: inherit;
  cursor: pointer;
  transition: color 150ms ease-out;
}
.proto-picker-item:hover { color: rgba(255, 255, 255, 0.85); }
.proto-picker-item:active { transform: scale(0.97); }
.proto-picker-item:focus-visible {
  outline: 2px solid rgba(255, 255, 255, 0.4);
  outline-offset: 2px;
}
.proto-picker-item[data-active] { color: #fff; }
`;

const VARIANTS = [
  { name: "Current", Rows: CurrentRows },
  { name: "Proposal", Rows: NodeRows },
];

function initialIndex() {
  const v = Number.parseInt(new URLSearchParams(window.location.search).get("v") ?? "", 10);
  return v >= 1 && v <= VARIANTS.length ? v - 1 : 0;
}

function Picker({ current, onChange }: { current: number; onChange: (i: number) => void }) {
  const navRef = React.useRef<HTMLElement>(null);
  const highlightRef = React.useRef<HTMLSpanElement>(null);
  const itemRefs = React.useRef<Array<HTMLButtonElement | null>>([]);

  React.useLayoutEffect(() => {
    const move = () => {
      const el = itemRefs.current[current];
      const hl = highlightRef.current;
      if (!el || !hl) return;
      hl.style.width = `${el.offsetWidth}px`;
      hl.style.transform = `translateX(${el.offsetLeft}px)`;
    };
    move();
    window.addEventListener("resize", move);
    return () => window.removeEventListener("resize", move);
  }, [current]);

  React.useEffect(() => {
    const id = requestAnimationFrame(() =>
      requestAnimationFrame(() => navRef.current?.setAttribute("data-ready", ""))
    );
    return () => cancelAnimationFrame(id);
  }, []);

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable) return;
      if (target.closest('[role="tree"],[role="treegrid"],[role="row"]')) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const num = Number.parseInt(e.key, 10);
      if (num >= 1 && num <= VARIANTS.length) onChange(num - 1);
      else if (e.key === "ArrowRight") onChange((current + 1) % VARIANTS.length);
      else if (e.key === "ArrowLeft") onChange((current - 1 + VARIANTS.length) % VARIANTS.length);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });

  return createPortal(
    <nav
      ref={navRef}
      className="proto-picker"
      aria-label="Prototype variants"
      data-react-aria-top-layer="true"
    >
      <style>{PICKER_CSS}</style>
      <span ref={highlightRef} className="proto-picker-highlight" aria-hidden="true" />
      {VARIANTS.map((variant, i) => (
        <button
          key={variant.name}
          type="button"
          ref={(el) => {
            itemRefs.current[i] = el;
          }}
          className="proto-picker-item"
          data-active={i === current ? "" : undefined}
          aria-current={i === current ? "true" : undefined}
          onClick={() => onChange(i)}
        >
          {variant.name}
        </button>
      ))}
    </nav>,
    document.body
  );
}

function CardCrash({ error }: { error: unknown }) {
  return (
    <div className="rounded-md border border-red-200 bg-red-50 p-3 text-red-900 text-xs dark:border-red-400/30 dark:bg-red-400/10 dark:text-red-200">
      <p className="font-medium">This card does not render today.</p>
      <p className="mt-1 font-mono">{error instanceof Error ? error.message : String(error)}</p>
      <p className="mt-1">
        node-property.tsx uses DataConflict without importing it, so any conflict on a property
        throws.
      </p>
    </div>
  );
}

function DiffOwnershipProto() {
  const { schema } = useSchema(PROPOSED_CHANGE_OBJECT);
  const [status] = useQueryState(QSP.STATUS);
  const [current, setCurrent] = React.useState(initialIndex);
  const Rows = VARIANTS[current]?.Rows ?? CurrentRows;

  const select = (i: number) => {
    setCurrent(i);
    const url = new URL(window.location.href);
    url.searchParams.set("v", String(i + 1));
    window.history.replaceState(window.history.state, "", url);
  };

  const cases = CASES.filter(({ node }) => {
    if (!status) return true;
    if (status === DIFF_STATUS.CONFLICT) return node.contains_conflict;
    return node.status === status;
  });

  return (
    <Content.Card>
      <Content.CardTitle
        title="Atlanta edge rollout"
        description={
          <div className="inline-flex items-center gap-1 text-xs">
            <span className="font-semibold text-custom-blue-green">Alice Martin</span>
            wants to merge
            <Badge variant="blue">
              <Icon icon="mdi:layers-triple" className="mr-1" />
              {DIFF_BRANCH}
            </Badge>
            into
            <Badge variant="green" className="items-center">
              <Icon icon="mdi:layers-triple" className="mr-1" />
              {BASE_BRANCH}
            </Badge>
          </div>
        }
        reload={() => prototypeOnly("Reload")}
        end={
          <ObjectHelpButton
            documentationUrl={schema?.documentation}
            kind={PROPOSED_CHANGE_OBJECT}
            className="ml-auto"
          />
        }
      />

      <ScrollArea scrollX scrollY={false} scrollBarClassName="hidden" className="shrink-0 border-b">
        <nav aria-label="Tabs">
          <Row className="items-end gap-4 px-4">
            <ProposedChangeTab to="/proposed-changes" label="Overview" />
            <ProposedChangeTab to={PATH} label="Data" count={NODES.length} />
            {OTHER_TABS.map((label) => (
              <ProposedChangeTab key={label} to="/proposed-changes" label={label} />
            ))}
          </Row>
        </nav>
      </ScrollArea>

      <div className="flex h-page-body-tabs flex-col overflow-hidden">
        <DiffHeader />
        <div className="grid grow grid-cols-4 overflow-hidden">
          <nav className="col-span-1 overflow-auto border-r p-4">
            <DiffTree nodes={cases.map(({ node }) => node)} className="w-full" />
          </nav>
          <main className="col-start-2 col-end-5 space-y-4 overflow-auto bg-background p-4">
            {cases.map(({ title, node }) => (
              <section key={node.uuid} aria-label={title} className="flex flex-col gap-1.5">
                <h2 className="text-foreground-muted text-xs tabular-nums">
                  {CASES.findIndex((item) => item.node === node) + 1}. {title}
                </h2>
                <ErrorBoundary
                  key={current}
                  fallbackRender={({ error }) => <CardCrash error={error} />}
                >
                  <NodeCard node={node}>
                    <Rows node={node} />
                  </NodeCard>
                </ErrorBoundary>
              </section>
            ))}
          </main>
        </div>
      </div>
      <Picker current={current} onChange={select} />
    </Content.Card>
  );
}

export const Component = DiffOwnershipProto;
