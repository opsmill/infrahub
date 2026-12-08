import { Button, Popover, PopoverTrigger } from "@infrahub/ui";
import { ChevronDownIcon } from "lucide-react";
import React from "react";

import { Icon } from "@/shared/components/display/icon";
import { Link } from "@/shared/components/ui/link";
import { useFormatDate } from "@/shared/context/date-preferences-context";
import { classNames } from "@/shared/utils/common";

import { getSchemaIcon } from "@/entities/schema/domain/rules/get-schema-icon";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import type { Given, LineageNode, LineageValue } from "./data";

////////////////////////////////////////////////////////////////////////////////////////////////////
// Owners and sources

export function NodeIcon({ kind }: { kind: string }) {
  const { schema } = useSchema(kind);
  return <Icon icon={getSchemaIcon(schema)} className="mt-0.5 shrink-0 text-foreground-muted" />;
}

/** One name per line with its schema icon; names wrap, they are never cut off. */
export function NodeList({ nodes }: { nodes: LineageNode[] }) {
  return (
    <ul className="flex min-w-0 flex-col gap-1">
      {nodes.map((node) => (
        <li key={node.id} className="flex min-w-0 items-start gap-1.5">
          <NodeIcon kind={node.kind} />
          <Link to={node.url ?? "#"} className="min-w-0 break-words">
            {node.label}
          </Link>
        </li>
      ))}
    </ul>
  );
}

const STATE_TEXT = {
  owners: { inherit: "Same owner as object", none: "No owner" },
  sources: { inherit: "Same source as object", none: "No source" },
} as const;

export function LineageText({ value, kind }: { value: LineageValue; kind: "owners" | "sources" }) {
  if (value.state === "own") return <NodeList nodes={value.nodes} />;
  return <span>{STATE_TEXT[kind][value.state]}</span>;
}

/** Labelled Owners and Sources lines; lines left as "same as object" are not shown unless asked. */
export function GivenRows({
  given,
  showInherit = false,
  className,
}: {
  given: Given;
  showInherit?: boolean;
  className?: string;
}) {
  const lines = (
    [
      ["owners", given.owners.nodes.length > 1 ? "Owners" : "Owner", given.owners],
      ["sources", given.sources.nodes.length > 1 ? "Sources" : "Source", given.sources],
    ] as const
  ).filter(([, , value]) => showInherit || value.state !== "inherit");

  if (lines.length === 0) return null;

  return (
    <dl
      className={classNames("grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 gap-y-1.5", className)}
    >
      {lines.map(([kind, label, value]) => (
        <React.Fragment key={kind}>
          <dt className="text-foreground-muted">{label}</dt>
          <dd className="min-w-0">
            <LineageText value={value} kind={kind} />
          </dd>
        </React.Fragment>
      ))}
    </dl>
  );
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// Metadata popover (the chosen design from /proto/metadata-popover)

const REVEAL_ON_ROW_HOVER =
  "in-aria-expanded:opacity-100 in-focus-visible:opacity-100 opacity-0 group-hover/metadata:opacity-100 [@media(hover:none)]:opacity-100";

export function MetadataPopover({
  label,
  revealOnHover = true,
  children,
}: {
  label: string;
  revealOnHover?: boolean;
  children: React.ReactNode;
}) {
  return (
    <PopoverTrigger>
      <Button
        size="xs"
        shape="circle"
        variant="ghost"
        className="text-foreground-muted"
        aria-label={label}
      >
        <Icon
          icon="mdi:information-slab-circle-outline"
          className={revealOnHover ? REVEAL_ON_ROW_HOVER : undefined}
        />
      </Button>

      <Popover className="max-h-[min(36rem,calc(100vh-2rem))] max-w-[min(26rem,calc(100vw-2rem))] overflow-y-auto overscroll-contain text-sm">
        {children}
      </Popover>
    </PopoverTrigger>
  );
}

export function PopoverHeader({ title }: { title: string }) {
  return (
    <div className="flex items-center justify-between gap-4 border-border-strong border-b p-1 pl-2">
      <div className="truncate py-0.5 font-semibold text-sm">{title}</div>
      <Button variant="ghost" size="xs" shape="circle" aria-label="Edit metadata">
        <Icon icon="mdi:pencil" className="text-custom-blue-500" />
      </Button>
    </div>
  );
}

export type TableRow = {
  name: string;
  value: React.ReactNode;
  /** When set, the value becomes a toggle and this card opens under the row, full width. */
  detail?: React.ReactNode;
};

/** Row dividers: the popover's strong line, or the card border's color inside a card. */
type Divider = "popover" | "card";

function DataRow({ row, divider }: { row: TableRow; divider: Divider | null }) {
  const [isOpen, setIsOpen] = React.useState(false);
  const detailId = React.useId();

  return (
    <div
      className={classNames(
        "col-span-2 grid grid-cols-subgrid",
        divider && "border-t",
        divider === "popover" && "border-border-strong",
        divider === "card" && "border-border"
      )}
    >
      <div className="whitespace-nowrap p-2 text-foreground-muted">{row.name}</div>
      <div className="flex min-w-0 justify-end p-2 text-right">
        {row.detail ? (
          <button
            type="button"
            aria-expanded={isOpen}
            aria-controls={detailId}
            onClick={() => setIsOpen((open) => !open)}
            className="-mr-1 flex min-w-0 max-w-full items-center gap-1.5 rounded-md px-1 transition-colors duration-150 ease-out hover:bg-border focus-visible:outline-2 focus-visible:outline-ring aria-expanded:bg-border"
          >
            {row.value}
            <ChevronDownIcon
              aria-hidden="true"
              className={classNames(
                "size-3.5 shrink-0 text-foreground-muted transition-transform duration-150 ease-out motion-reduce:transition-none",
                isOpen && "rotate-180"
              )}
            />
          </button>
        ) : (
          <div className="min-w-0">{row.value}</div>
        )}
      </div>
      {row.detail && (
        <div id={detailId} hidden={!isOpen} className="col-span-2 min-w-0 px-2 pb-2">
          <div className="overflow-hidden rounded-lg border border-border bg-content">
            {row.detail}
          </div>
        </div>
      )}
    </div>
  );
}

export function Table({ rows, divider = "popover" }: { rows: TableRow[]; divider?: Divider }) {
  return (
    <div className="grid grid-cols-[auto_minmax(0,1fr)] text-sm">
      {rows.map((row, index) => (
        <DataRow key={row.name} row={row} divider={index === 0 ? null : divider} />
      ))}
    </div>
  );
}

function DetailCard({ heading, nodes }: { heading: React.ReactNode; nodes?: LineageNode[] }) {
  return (
    <div className="text-left">
      <div className="border-border border-b px-3 py-2 text-foreground-muted text-xs last:border-b-0">
        {heading}
      </div>
      {nodes && (
        <ul className="divide-y divide-border">
          {nodes.map((node) => (
            <li key={node.id} className="flex min-w-0 items-start gap-2 px-3 py-2">
              <NodeIcon kind={node.kind} />
              <Link to="#" className="min-w-0 break-words">
                {node.label}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function NodeInline({ node }: { node: LineageNode }) {
  return (
    <span className="flex min-w-0 items-center gap-1.5">
      <NodeIcon kind={node.kind} />
      <span className="truncate">{node.label}</span>
    </span>
  );
}

/** Owners as in the metadata popover: one shows directly, several collapse to a count that opens a card. */
export function ownersRow(nodes: LineageNode[], heading: React.ReactNode): TableRow {
  const name = nodes.length > 1 ? "Owners" : "Owner";
  if (nodes.length === 0) return { name, value: "-" };
  return {
    name,
    value:
      nodes.length === 1 ? <NodeInline node={nodes[0]!} /> : <span>{nodes.length} owners</span>,
    detail: <DetailCard heading={heading} nodes={nodes} />,
  };
}

export function sourceRow(source: LineageNode | null): TableRow {
  return {
    name: "Source",
    value: source ? (
      <Link to="#" className="block max-w-52 truncate">
        {source.label}
      </Link>
    ) : (
      "-"
    ),
  };
}

/** Given owners or sources inside the popover: same anatomy as the profile's own rows. */
export function givenRows(given: Given): TableRow[] {
  const ownersValue = given.owners;
  const owners: TableRow =
    ownersValue.state === "own"
      ? ownersRow(ownersValue.nodes, "Set on this profile, given to every device using it")
      : { name: "Owner", value: STATE_TEXT.owners[ownersValue.state] };

  const sourcesValue = given.sources;
  const sources: TableRow =
    sourcesValue.state === "own"
      ? sourcesValue.nodes.length === 1
        ? sourceRow(sourcesValue.nodes[0]!)
        : {
            name: "Sources",
            value: <span>{sourcesValue.nodes.length} sources</span>,
            detail: (
              <DetailCard
                heading="Set on this profile, given to every device using it"
                nodes={sourcesValue.nodes}
              />
            ),
          }
      : { name: "Source", value: STATE_TEXT.sources[sourcesValue.state] };

  return [owners, sources];
}

export function useDateRows(
  rows: Array<{ verb: string; at: string | null; by?: string | null }>
): TableRow[] {
  const { formatDate } = useFormatDate();
  return rows.map(({ verb, at, by }) => ({
    name: verb,
    value: at ? (
      <div className="flex flex-col items-end">
        <span>
          {formatDate(at, "relative")}
          {by && (
            <>
              {" "}
              by <Link to="#">{by}</Link>
            </>
          )}
        </span>
        <span className="text-foreground-muted text-xs">{formatDate(at, "datetime")}</span>
      </div>
    ) : (
      "-"
    ),
  }));
}
