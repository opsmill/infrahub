import { Button, Popover, PopoverTrigger, Tooltip } from "@infrahub/ui";
import React from "react";
import { toast } from "react-toastify";

import { Icon } from "@/shared/components/display/icon";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { getSchemaIcon } from "@/entities/schema/domain/rules/get-schema-icon";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import type { LinkInfo, Scenario } from "./data";
import { ownersRow, sourceRow, sourcesRow, Table, useDateRows } from "./popover-kit";
import { PopoverHeader } from "./shared";

const ScenarioContext = React.createContext<Scenario | null>(null);
export const ScenarioProvider = ScenarioContext;

export function useScenario() {
  const scenario = React.use(ScenarioContext);
  if (!scenario) throw new Error("Prototype scenario is missing");
  return scenario;
}

const onEditPrototype = () =>
  toast(
    <Alert
      type={ALERT_TYPES.INFO}
      message="Prototype: the edit Sheet is not part of this exploration."
    />,
    { toastId: "proto-relationship-edit" }
  );

function SchemaKindIcon({ kind }: { kind: string }) {
  const { schema } = useSchema(kind);
  return <Icon icon={getSchemaIcon(schema)} />;
}

/** The owners and sources of the relationship, which apply to all its peers at once. */
export function RelationshipMetadataContent({ relationship }: { relationship: RelationshipRef }) {
  const { ownership, sources } = useScenario();
  return (
    <div className="w-80 max-w-full">
      <PopoverHeader
        title={relationship.label}
        icon={<SchemaKindIcon kind={relationship.peerKind} />}
        onEdit={onEditPrototype}
      />
      <Table rows={[ownersRow(ownership, "relationship"), sourcesRow(sources)]} />
    </div>
  );
}

/** One peer link: who linked it, who last changed it, and its source. */
export function LinkMetadataContent({
  label,
  peerKind,
  link,
}: {
  label: string;
  peerKind: string;
  link: LinkInfo;
}) {
  const dateRows = useDateRows([
    { verb: "Created", at: link.createdAt, by: link.createdBy },
    { verb: "Updated", at: link.updatedAt, by: link.updatedBy },
  ]);
  return (
    <div className="w-80 max-w-full">
      <PopoverHeader title={label} icon={<SchemaKindIcon kind={peerKind} />} />
      <Table rows={[...dateRows, sourceRow(link.source)]} />
    </div>
  );
}

/** The relationship as the page knows it: its label and the kind of its peers. */
export type RelationshipRef = { label: string; peerKind: string };

const INFO_ICON = "mdi:information-slab-circle-outline";

/** Hangs from the whole tab, left aligned, so it reads as the tab's metadata rather than the icon's. */
function RelationshipPopover({
  relationship,
  anchorRef,
  children,
}: {
  relationship: RelationshipRef;
  anchorRef: React.RefObject<HTMLElement | null>;
  children: React.ReactNode;
}) {
  return (
    <PopoverTrigger>
      {children}
      <Popover
        triggerRef={anchorRef}
        placement="bottom start"
        className="max-w-[calc(100vw-2rem)] overflow-y-auto overscroll-contain text-sm"
      >
        <RelationshipMetadataContent relationship={relationship} />
      </Popover>
    </PopoverTrigger>
  );
}

export interface TabTriggerProps {
  relationship: RelationshipRef;
  /** The tab the popover hangs from. */
  tabRef: React.RefObject<HTMLElement | null>;
}

/**
 * Opens from zero width while the tab is hovered, holds keyboard focus, or has the popover open,
 * so the label and the count sit centered at rest. Leaving is faster than entering.
 */
export function TabRevealSlot({ relationship, tabRef }: TabTriggerProps) {
  const name = `${relationship.label} metadata`;
  return (
    <span className="relative z-10 grid grid-cols-[0fr] transition-[grid-template-columns] duration-150 ease-in group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:grid-cols-[1fr] group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:duration-250 group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none">
      <span className="flex min-w-0 overflow-clip [overflow-clip-margin:8px]">
        <RelationshipPopover relationship={relationship} anchorRef={tabRef}>
          <Tooltip message={name}>
            <Button
              variant="ghost"
              size="xxs"
              shape="circle"
              aria-label={`View ${name}`}
              className="-mr-1 ml-1 size-3.5 h-3.5 text-current opacity-70 before:absolute before:-inset-1.5 after:absolute after:-inset-[3px] after:rounded-full after:bg-current after:opacity-0 after:transition-opacity after:duration-150 focus-visible:opacity-100 aria-expanded:opacity-100 aria-expanded:after:opacity-10 data-hovered:bg-transparent data-pressed:bg-transparent data-hovered:opacity-100 data-hovered:after:opacity-10"
            >
              <span className="flex scale-50 opacity-0 transition-[opacity,scale] duration-150 ease-in group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:scale-100 group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:opacity-100 group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:duration-250 group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none">
                <Icon icon={INFO_ICON} className="text-sm" />
              </span>
            </Button>
          </Tooltip>
        </RelationshipPopover>
      </span>
    </span>
  );
}

/** The count fades out and the info button fades in at its place: the tab never changes width. */
export function TabCountSwap({
  relationship,
  tabRef,
  count,
  badge,
}: TabTriggerProps & { count: number | undefined; badge: React.ReactNode }) {
  const name = `${relationship.label} metadata`;
  return (
    <span className="relative z-10 grid h-5 place-items-center">
      <span className="pointer-events-none col-start-1 row-start-1 flex transition-[opacity,scale] duration-150 ease-in group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:scale-75 group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:opacity-0 group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:duration-250 group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none">
        {badge}
      </span>
      <RelationshipPopover relationship={relationship} anchorRef={tabRef}>
        <Tooltip message={name}>
          <Button
            variant="ghost"
            size="xxs"
            aria-label={`${count ?? ""} ${relationship.label}, view ${name}`}
            className="col-start-1 row-start-1 size-5 h-5 scale-50 rounded-sm text-current opacity-0 transition-[opacity,scale] duration-150 ease-in before:absolute before:inset-0 group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:scale-100 group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:opacity-100 group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:duration-250 group-[:is(:hover,:has(:focus-visible),:has([aria-expanded=true]))]/tab:ease-[cubic-bezier(0.23,1,0.32,1)] data-hovered:bg-transparent data-pressed:bg-transparent motion-reduce:transition-none"
          >
            <Icon icon={INFO_ICON} className="text-base" />
          </Button>
        </Tooltip>
      </RelationshipPopover>
    </span>
  );
}
