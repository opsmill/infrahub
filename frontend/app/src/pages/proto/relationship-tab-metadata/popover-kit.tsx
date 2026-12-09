import { ChevronDownIcon } from "lucide-react";
import React from "react";

import { Icon } from "@/shared/components/display/icon";
import { useFormatDate } from "@/shared/context/date-preferences-context";
import { classNames } from "@/shared/utils/common";

import { ACCOUNT_GROUP_OBJECT, ACCOUNT_OBJECT } from "@/entities/role-manager/domain/model/account";
import { getSchemaIcon } from "@/entities/schema/domain/rules/get-schema-icon";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import type { Owner, Ownership, Source } from "./data";
import { isSpecialSource, Name, NodeLink, SpecialBadge } from "./shared";

export type Row = {
  name: string;
  /** What the row shows closed. */
  value: React.ReactNode;
  /** When set, the value becomes a toggle and this card opens under the row, full width. */
  detail?: React.ReactNode;
};

/** The value toggles a card that opens under the row, inside the metadata popover. */
function TableRow({ row, isFirst }: { row: Row; isFirst: boolean }) {
  const [isOpen, setIsOpen] = React.useState(false);
  const detailId = React.useId();

  return (
    <div
      className={classNames(
        "col-span-2 grid grid-cols-subgrid",
        !isFirst && "border-border-strong border-t"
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

export function Table({ rows }: { rows: Row[] }) {
  return (
    <div className="grid grid-cols-[auto_minmax(0,1fr)] text-sm">
      {rows.map((row, index) => (
        <TableRow key={row.name} row={row} isFirst={index === 0} />
      ))}
    </div>
  );
}

function DetailCard({
  heading,
  children,
}: {
  heading?: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <div className="text-left">
      {heading && (
        <div className="flex flex-wrap items-center gap-1.5 border-border border-b px-3 py-2 text-foreground-muted text-xs last:border-b-0">
          {heading}
        </div>
      )}
      {children && <ul className="divide-y divide-border">{children}</ul>}
    </div>
  );
}

function CardItem({ leading, children }: { leading: React.ReactNode; children: React.ReactNode }) {
  return (
    <li className="flex min-w-0 items-center gap-2 px-3 py-2">
      {leading}
      <span className="min-w-0 flex-1">{children}</span>
    </li>
  );
}

/** The schema icon of the owner's kind, like everywhere else a node is shown. */
export function OwnerIcon({ owner }: { owner: Owner }) {
  const { schema } = useSchema(owner.kind === "group" ? ACCOUNT_GROUP_OBJECT : ACCOUNT_OBJECT);
  return <Icon icon={getSchemaIcon(schema)} className="shrink-0 text-foreground-muted" />;
}

/** Where the owners come from; only shown inside the opened card. */
export function OwnersHeading({ ownership, self }: { ownership: Ownership; self: string }) {
  if (ownership.state === "none") return <>Set to no owner on this {self}</>;
  if (ownership.state === "own" || ownership.origin?.type === "field")
    return <>Set on this {self}</>;
  const origin = ownership.origin;
  if (!origin) return null;
  switch (origin.type) {
    case "node":
      return <>Inherited from the node</>;
    case "profile":
    case "template":
      return (
        <>
          Inherited from <SpecialBadge special={{ kind: origin.type, label: origin.label }} />
        </>
      );
    case "parent":
      return (
        <>
          Inherited from parent <NodeLink>{origin.label}</NodeLink>
        </>
      );
    default:
      return null;
  }
}

export function ownersRow(ownership: Ownership, self: string): Row {
  const { owners } = ownership;
  const name = owners.length > 1 ? "Owners" : "Owner";

  if (owners.length === 0) {
    if (ownership.state !== "none") return { name, value: "-" };
    return {
      name,
      value: "-",
      detail: <DetailCard heading={<OwnersHeading ownership={ownership} self={self} />} />,
    };
  }

  const first = owners[0]!;
  return {
    name,
    value:
      owners.length === 1 ? (
        <span className="flex min-w-0 items-center gap-1.5">
          <OwnerIcon owner={first} />
          <span className="truncate">{first.label}</span>
        </span>
      ) : (
        <span>{owners.length} owners</span>
      ),
    detail: (
      <DetailCard heading={<OwnersHeading ownership={ownership} self={self} />}>
        {owners.map((owner) => (
          <CardItem key={owner.id} leading={<OwnerIcon owner={owner} />}>
            <Name label={owner.label} fill />
          </CardItem>
        ))}
      </DetailCard>
    ),
  };
}

export function sourceRow(source: Source | null): Row {
  return { name: "Source", value: source ? <SourceName source={source} /> : "-" };
}

function SourceName({ source, fill = false }: { source: Source; fill?: boolean }) {
  if (isSpecialSource(source)) return <SpecialBadge special={source} />;
  return <Name label={source.label} to={source.url} fill={fill} />;
}

const SOURCE_SCHEMA_KIND: Record<Source["kind"], string | null> = {
  account: ACCOUNT_OBJECT,
  repository: "CoreRepository",
  "number-pool": "CoreNumberPool",
  profile: null,
  template: null,
};

/** Profiles and templates carry their icon in their badge. */
function SourceIcon({ source }: { source: Source }) {
  const { schema } = useSchema(SOURCE_SCHEMA_KIND[source.kind] ?? undefined);
  if (!SOURCE_SCHEMA_KIND[source.kind]) return null;
  return <Icon icon={getSchemaIcon(schema)} className="shrink-0 text-foreground-muted" />;
}

export function sourcesRow(sources: Source[]): Row {
  if (sources.length < 2) return sourceRow(sources[0] ?? null);
  return {
    name: "Sources",
    value: <span>{sources.length} sources</span>,
    detail: (
      <DetailCard>
        {sources.map((source) => (
          <CardItem key={source.id} leading={<SourceIcon source={source} />}>
            <SourceName source={source} fill />
          </CardItem>
        ))}
      </DetailCard>
    ),
  };
}

export function useDateRows(
  rows: Array<{ verb: string; at: string | null; by?: string | null }>
): Row[] {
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
              by <NodeLink>{by}</NodeLink>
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
