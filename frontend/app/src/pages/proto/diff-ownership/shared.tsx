import { Card, CardContent, Tooltip } from "@infrahub/ui";
import { FileStack, FolderGit2, User, Users, UserX } from "lucide-react";
import React from "react";
import { Link, useLocation } from "react-router";

import Accordion from "@/shared/components/display/accordion";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { QSP } from "@/shared/config/qsp";
import { classNames } from "@/shared/utils/common";

import { BadgeConflict } from "@/entities/diff/ui/diff-badge";
import type {
  DiffAttribute,
  DiffNode,
  DiffProperty,
  DiffStatus,
  PropertyType,
} from "@/entities/diff/ui/node-diff/types";
import { DiffBadge, DiffRow } from "@/entities/diff/ui/node-diff/utils";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { PARTIES, type PartyKind } from "./data";

export const BASE_BRANCH = "main";
export const DIFF_BRANCH = "atl1-edge-rollout-2026-q4";

/* ---------- Reserved field names from PR #11620 ---------- */

export type Holder =
  | { scope: "node"; kind: "owners" | "sources" | "target_owners" }
  | { scope: "field"; field: string; kind: "owners" | "target_owners" };

export function holderOf(name: string): Holder | null {
  if (name === "node_metadata__owners") return { scope: "node", kind: "owners" };
  if (name === "node_metadata__sources") return { scope: "node", kind: "sources" };
  if (name === "node_metadata__target_owners") return { scope: "node", kind: "target_owners" };
  if (name.endsWith("__target_owners"))
    return {
      scope: "field",
      field: name.slice(0, -"__target_owners".length),
      kind: "target_owners",
    };
  if (name.endsWith("__owners"))
    return { scope: "field", field: name.slice(0, -"__owners".length), kind: "owners" };
  return null;
}

const LIST_TYPES: PropertyType[] = ["HAS_OWNER", "HAS_SOURCE"];
export const isListProperty = (property: DiffProperty) =>
  LIST_TYPES.includes(property.property_type);
export const valuePropertyOf = (attribute: DiffAttribute) =>
  attribute.properties.find((p) => p.property_type === "HAS_VALUE");
export const listPropertiesOf = (attribute: DiffAttribute) =>
  attribute.properties.filter(isListProperty);

/** "Device", or the kind that a template or a profile gives values to. */
export function useNodeWords(kind: string) {
  const { schema } = useSchema(kind);
  const targetKind = kind.replace(/^(Template|Profile)/, "");
  const { schema: targetSchema } = useSchema(targetKind);
  const target = (targetSchema?.label ?? targetKind).toLowerCase();
  if (kind.startsWith("Template")) return { node: "Template", target: `${target}s` };
  if (kind.startsWith("Profile")) return { node: "Profile", target: `${target}s` };
  return { node: schema?.label ?? kind, target: `${target}s` };
}

export function holderTitle(holder: Holder, words: { node: string; target: string }) {
  if (holder.scope === "node") {
    if (holder.kind === "owners") return `${words.node} owners`;
    if (holder.kind === "sources") return `${words.node} sources`;
    return `Owners given to ${words.target}`;
  }
  if (holder.kind === "owners") return `${holder.field} owners`;
  return `${holder.field} owners given to ${words.target}`;
}

/* ---------- Owner lists ---------- */

/** What a list holds; a null list means inherit for owners, and nothing for sources and given owners. */
export type ListType = "owners" | "sources" | "given_owners";

export type ListSide =
  | { state: "inherit" }
  | { state: "none" }
  | { state: "not_given" }
  | { state: "list"; ids: string[] };

export function parseList(value: unknown, listType: ListType = "owners"): ListSide {
  if (value == null || value === "NULL") {
    if (listType === "sources") return { state: "none" };
    if (listType === "given_owners") return { state: "not_given" };
    return { state: "inherit" };
  }
  const ids = JSON.parse(String(value)) as string[];
  return ids.length ? { state: "list", ids } : { state: "none" };
}

export const listIds = (side: ListSide) => (side.state === "list" ? side.ids : []);

const byLabel = (ids: string[]) =>
  [...ids].sort((a, b) =>
    (PARTIES.get(a)?.label ?? "~").localeCompare(PARTIES.get(b)?.label ?? "~")
  );

const PARTY_ICON: Record<PartyKind, typeof User> = {
  group: Users,
  account: User,
  repository: FolderGit2,
  profile: FileStack,
};

const PARTY_KIND_LABEL: Record<PartyKind, string> = {
  group: "Account group",
  account: "Account",
  repository: "Repository",
  profile: "Profile",
};

export type TokenChange = "added" | "removed" | undefined;

export function PartyToken({
  id,
  isSource,
  change,
}: {
  id: string;
  isSource?: boolean;
  change?: TokenChange;
}) {
  const party = PARTIES.get(id);
  const PartyIcon = party ? PARTY_ICON[party.kind] : UserX;
  const label = party?.label ?? (isSource ? "deleted source" : "deleted owner");

  return (
    <Tooltip
      message={party ? PARTY_KIND_LABEL[party.kind] : "Deleted on the branch"}
      nonInteractiveTrigger
    >
      <span
        className={classNames(
          "inline-flex min-w-0 max-w-full items-center gap-1 rounded-md border px-1.5 py-0.5 font-normal text-xs leading-4",
          !change && "border-border bg-content text-foreground",
          change === "added" &&
            "border-green-200 bg-green-50 font-medium text-green-900 dark:border-green-400/30 dark:bg-green-400/10 dark:text-green-300",
          change === "removed" &&
            "border-red-200 bg-red-50 text-red-800 line-through decoration-red-400/70 dark:border-red-400/30 dark:bg-red-400/10 dark:text-red-300",
          !party && !change && "text-foreground-muted"
        )}
      >
        <PartyIcon aria-hidden="true" className="size-3 shrink-0 opacity-70" />
        <span className="truncate">{label}</span>
        {change && <span className="sr-only">({change})</span>}
      </span>
    </Tooltip>
  );
}

export function StateWord({ side, listType }: { side: ListSide; listType: ListType }) {
  switch (side.state) {
    case "not_given":
      return (
        <Tooltip
          message="Gives no owners: the nodes keep their own owners or inherit them."
          nonInteractiveTrigger
        >
          <span className="text-foreground-muted underline decoration-dotted underline-offset-2">
            None given
          </span>
        </Tooltip>
      );
    case "inherit":
      return (
        <Tooltip
          message="Comes from a profile, the template or the parent node. The diff does not list those owners."
          nonInteractiveTrigger
        >
          <span className="text-foreground-muted underline decoration-dotted underline-offset-2">
            Inherited
          </span>
        </Tooltip>
      );
    case "none":
      if (listType === "sources") return <span className="text-foreground-muted">No sources</span>;
      return (
        <Tooltip
          message="Set on purpose: nobody owns it, and it does not inherit owners."
          nonInteractiveTrigger
        >
          <span className="text-foreground-muted underline decoration-dotted underline-offset-2">
            No owner
          </span>
        </Tooltip>
      );
    default:
      return null;
  }
}

/** The whole list at one end of the diff, with the items that the other end lacks marked. */
export function ListValue({
  value,
  other,
  side,
  listType,
}: {
  value: unknown;
  other: unknown;
  side: "previous" | "new";
  listType: ListType;
}) {
  const parsed = parseList(value, listType);
  if (parsed.state !== "list") return <StateWord side={parsed} listType={listType} />;

  const isSource = listType === "sources";
  const otherIds = listIds(parseList(other, listType));
  return (
    <span className="flex min-w-0 flex-wrap gap-1 py-0.5">
      {byLabel(parsed.ids).map((id) => (
        <PartyToken
          key={id}
          id={id}
          isSource={isSource}
          change={otherIds.includes(id) ? undefined : side === "previous" ? "removed" : "added"}
        />
      ))}
    </span>
  );
}

export const isTemplateMark = (property: DiffProperty) => {
  const previous = parseList(property.previous_value);
  const next = parseList(property.new_value);
  return (
    previous.state === "list" &&
    next.state === "list" &&
    previous.ids.length === next.ids.length &&
    previous.ids.every((id) => next.ids.includes(id))
  );
};

export function TemplateMarkNote() {
  return (
    <Tooltip
      message="Both ends have the same owners. The diff reports it because the owners stopped being a copy from the object template."
      nonInteractiveTrigger
    >
      <span className="text-foreground-muted underline decoration-dotted underline-offset-2">
        Same owners, no longer copied from the template
      </span>
    </Tooltip>
  );
}

/** What the target branch changed on the same owners. */
export function ConflictLine({ property }: { property: DiffProperty }) {
  if (!property.conflict) return null;
  return (
    <div className="grid grid-cols-3 pl-8 text-xs">
      <div className="py-2 pl-4 text-foreground-muted">Also changed on {BASE_BRANCH}</div>
      <div className="col-span-2 flex items-center gap-2 p-2">
        <ListValue
          value={property.conflict.base_branch_value}
          other={property.conflict.diff_branch_value}
          side="previous"
          listType="owners"
        />
      </div>
    </div>
  );
}

export function TitleWithConflict({
  title,
  conflict,
  className = "font-semibold",
}: {
  title: React.ReactNode;
  conflict?: boolean;
  className?: string;
}) {
  return (
    <div className={classNames("flex items-center gap-2 py-3 pr-2", className)}>
      {title}
      {conflict && <BadgeConflict>Conflict</BadgeConflict>}
    </div>
  );
}

/* ---------- Card chrome: copy of the production diff node card ---------- */

export function NodeCard({ node, children }: { node: DiffNode; children?: React.ReactNode }) {
  const { schema } = useSchema(node.kind);
  const { hash } = useLocation();
  const ref = React.useRef<HTMLDivElement>(null);
  const isSelected = hash === `#${node.uuid}`;

  React.useEffect(() => {
    if (isSelected) ref.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [hash]);

  return (
    <Card
      ref={ref}
      id={node.uuid}
      className={classNames(isSelected && "ring-2 ring-custom-blue-500")}
    >
      <CardContent>
        <Accordion
          defaultOpen
          title={
            <div className="group flex items-center gap-2 py-2 pr-2 text-xs">
              <DiffBadge status={node.status} hasConflicts={node.contains_conflict} />
              <Badge variant="white">
                {schema?.namespace && (
                  <span className="text-foreground-muted">
                    {schema.namespace} <span className="mx-2">›</span>
                  </span>
                )}
                {schema?.label || schema?.name || node.kind}
              </Badge>
              <Link
                to={getObjectDetailsUrl(node.kind, node.uuid, [
                  { name: QSP.BRANCH, value: DIFF_BRANCH },
                ])}
                className="px-2 py-1 font-medium text-foreground hover:text-accent hover:underline"
                onClick={(e) => e.stopPropagation()}
              >
                {node.label}
              </Link>
            </div>
          }
          className="rounded-md border bg-content-strong dark:bg-white/5"
        >
          <div className="divide-y border-t bg-content">
            <div className="grid grid-cols-3 pl-8">
              <Badge variant="green" className="col-start-2 col-end-3 bg-transparent">
                <Icon icon="mdi:layers-triple" className="mr-1" /> {BASE_BRANCH}
              </Badge>
              <Badge variant="blue" className="bg-transparent">
                <Icon icon="mdi:layers-triple" className="mr-1" /> {DIFF_BRANCH}
              </Badge>
            </div>
            {children}
          </div>
        </Accordion>
      </CardContent>
    </Card>
  );
}

/** One owner or source list as a before/after row, in the columns of the diff. */
export function ListPropertyRow({
  property,
  status,
  title,
  listType,
  nested,
}: {
  property: DiffProperty;
  status: DiffStatus;
  title: React.ReactNode;
  listType: ListType;
  nested?: boolean;
}) {
  const isAdded = property.status === "ADDED";

  return (
    <DiffRow
      status={status}
      iconClassName={nested ? "left-4" : undefined}
      hasConflicts={!!property.conflict}
      title={
        <TitleWithConflict
          title={title}
          conflict={!!property.conflict}
          className={nested ? "pl-4" : "font-semibold"}
        />
      }
      left={
        isAdded ? null : (
          <ListValue
            value={property.previous_value}
            other={property.new_value}
            side="previous"
            listType={listType}
          />
        )
      }
      leftClassName="font-normal"
      rightClassName="font-normal"
      right={
        <span className="flex min-w-0 flex-col gap-1">
          <ListValue
            value={property.new_value}
            other={isAdded ? null : property.previous_value}
            side="new"
            listType={listType}
          />
          {isTemplateMark(property) && <TemplateMarkNote />}
        </span>
      }
    >
      {property.conflict && <ConflictLine property={property} />}
    </DiffRow>
  );
}
