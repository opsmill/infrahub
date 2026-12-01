import { Button, Popover, PopoverTrigger, Tooltip } from "@infrahub/ui";
import React from "react";
import { toast } from "react-toastify";

import { Icon } from "@/shared/components/display/icon";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { getSchemaIcon } from "@/entities/schema/domain/rules/get-schema-icon";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import type { LinkInfo, Scenario } from "./data";
import { ownersRow, sourceRow, Table, useDateRows } from "./popover-kit";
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

/** The owners of the relationship: the only metadata the API returns for all peers at once. */
export function RelationshipMetadataContent({ relationship }: { relationship: RelationshipRef }) {
  const { ownership } = useScenario();
  return (
    <div className="w-80 max-w-full">
      <PopoverHeader
        title={relationship.label}
        icon={<SchemaKindIcon kind={relationship.peerKind} />}
        onEdit={onEditPrototype}
      />
      <Table rows={[ownersRow(ownership, "relationship")]} />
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

function RelationshipPopover({
  relationship,
  children,
}: {
  relationship: RelationshipRef;
  children: React.ReactNode;
}) {
  return (
    <PopoverTrigger>
      {children}
      <Popover
        placement="bottom start"
        className="max-w-[calc(100vw-2rem)] overflow-y-auto overscroll-contain text-sm"
      >
        <RelationshipMetadataContent relationship={relationship} />
      </Popover>
    </PopoverTrigger>
  );
}

/** Square sibling of the Columns button, with a tooltip naming what it opens. */
export function RelationshipInfoButton({ relationship }: { relationship: RelationshipRef }) {
  const name = `${relationship.label} metadata`;
  return (
    <RelationshipPopover relationship={relationship}>
      <Tooltip message={name}>
        <Button variant="input" size="sm" shape="square" aria-label={`View ${name}`}>
          <Icon icon={INFO_ICON} className="text-base text-foreground-muted" />
        </Button>
      </Tooltip>
    </RelationshipPopover>
  );
}

/** Same control as Columns, with the words saying what it opens. */
export function RelationshipMetadataButton({ relationship }: { relationship: RelationshipRef }) {
  return (
    <RelationshipPopover relationship={relationship}>
      <Button variant="input" size="sm" className="gap-1.5">
        <Icon icon={INFO_ICON} className="text-base text-foreground-muted" />
        {relationship.label} metadata
      </Button>
    </RelationshipPopover>
  );
}

/** The relationship named at the start of the toolbar, like a field label on the Details tab. */
export function RelationshipTitle({ relationship }: { relationship: RelationshipRef }) {
  const name = `${relationship.label} metadata`;
  return (
    <div className="flex items-center gap-1 pl-1">
      <span className="flex text-base text-foreground-muted">
        <SchemaKindIcon kind={relationship.peerKind} />
      </span>
      <h2 className="font-semibold text-sm">{relationship.label}</h2>
      <RelationshipPopover relationship={relationship}>
        <Tooltip message={name}>
          <Button
            variant="ghost"
            size="xs"
            shape="circle"
            className="text-foreground-muted aria-expanded:bg-border"
            aria-label={`View ${name}`}
          >
            <Icon icon={INFO_ICON} className="text-base" />
          </Button>
        </Tooltip>
      </RelationshipPopover>
    </div>
  );
}

/** Info button inside the active tab: tinted like the tab, with its own hover so it reads as a separate control. */
export function TabInfoButton({ relationship }: { relationship: RelationshipRef }) {
  const name = `${relationship.label} metadata`;
  return (
    <RelationshipPopover relationship={relationship}>
      <Tooltip message={name}>
        <Button
          variant="ghost"
          size="xxs"
          shape="circle"
          className="text-current opacity-70 aria-expanded:bg-custom-blue-600/10 aria-expanded:opacity-100 data-hovered:bg-custom-blue-600/10 data-hovered:opacity-100"
          aria-label={`View ${name}`}
        >
          <Icon icon={INFO_ICON} className="text-base" />
        </Button>
      </Tooltip>
    </RelationshipPopover>
  );
}
