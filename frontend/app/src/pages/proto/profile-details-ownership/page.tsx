import { Button, Card, CardHeader, ScrollArea } from "@infrahub/ui";
import { EyeIcon, EyeOffIcon } from "lucide-react";
import React from "react";
import { useLocation } from "react-router";

import { CopyToClipboardButton } from "@/shared/components/buttons/copy-to-clipboard-button";
import { RefreshButton } from "@/shared/components/buttons/refresh-button";
import { Col, Row } from "@/shared/components/container";
import ErrorScreen from "@/shared/components/errors/error-screen";
import Content from "@/shared/components/layout/content";
import { DetailsLayout } from "@/shared/components/layout/details-layout";
import { HeaderContainer } from "@/shared/components/layout/header-container";
import { Link, LinkTab } from "@/shared/components/ui/link";
import { useTitle } from "@/shared/hooks/useTitle";
import { sortByOrderWeight } from "@/shared/utils/common";

import { ObjectAttributeValue } from "@/entities/nodes/getObjectItemDisplayValue";
import type {
  NodeAttributeWithMetadata,
  NodeCore,
  NodeObjectWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { getAttributesVisibleInDetailedView } from "@/entities/nodes/object/domain/rules/get-attributes-visible-in-detailed-view";
import { getRelationshipsVisibleInTab } from "@/entities/nodes/object/domain/rules/get-relationships-visible-in-tab";
import { hasExtraFields } from "@/entities/nodes/object/domain/rules/has-extra-fields";
import { isRelationshipVisibleInSummary } from "@/entities/nodes/object/domain/rules/is-relationship-visible-in-summary";
import { DetailsButtons } from "@/entities/nodes/object/ui/object-details/action-buttons/details-buttons";
import { ObjectActivitiesCard } from "@/entities/nodes/object/ui/object-details/object-activities-card";
import { ObjectDetailsMenu } from "@/entities/nodes/object/ui/object-details/object-details-menu";
import { ObjectProfilesGroupsCard } from "@/entities/nodes/object/ui/object-details/object-profiles-groups-card";
import { ObjectTaskTab, RelationshipTab } from "@/entities/nodes/object/ui/object-tabs";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { RequireObjectPermissions } from "@/entities/permission/ui/require-object-permissions";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import { TASK_TARGET } from "@/entities/tasks/domain/model/task";

import {
  DEVICE_GIVEN,
  FIELDS,
  type FieldMock,
  type Given,
  PROFILE_ID,
  PROFILE_KIND,
  PROFILE_NAME,
  PROFILE_OWN,
} from "./data";
import {
  givenRows,
  MetadataPopover,
  ownersRow,
  PopoverHeader,
  sourceRow,
  Table,
  type TableRow,
  useDateRows,
} from "./metadata";

export type ProfileRow = {
  schema: AttributeSchema | RelationshipSchema;
  label: string;
  mock: FieldMock;
};

const OBJECT_DATA = {
  id: PROFILE_ID,
  display_label: PROFILE_NAME,
  __typename: PROFILE_KIND,
} as NodeObjectWithMetadata;

export function useProfileRows(schema: ModelSchema, showExtra = false): ProfileRow[] {
  const attributes = getAttributesVisibleInDetailedView(schema.attributes ?? []);
  const relationships = (schema.relationships ?? []).filter(isRelationshipVisibleInSummary);
  return sortByOrderWeight([...attributes, ...relationships])
    .filter((field) => showExtra || field.display !== "extra")
    .map((field) => ({
      schema: field,
      label: field.label ?? field.name,
      mock: FIELDS[field.name] ?? {
        value: null,
        given: null,
        own: FIELDS.description!.own,
      },
    }));
}

const NODE_FIELDS = {
  updated_at: "",
  is_default: false,
  is_from_profile: false,
  is_protected: false,
  is_visible: true,
  source: null,
  owner: null,
};

export const isManyRelationship = (row: ProfileRow) =>
  isRelationshipSchema(row.schema) && row.schema.cardinality === "many";

/** The value as the real rows render it; a many relationship carries one popover per peer. */
export function FieldValue({ row }: { row: ProfileRow }) {
  const { schema, mock } = row;

  if (isRelationshipSchema(schema)) {
    if (schema.cardinality === "many") {
      const peers = (mock.value as NodeCore[] | null) ?? [];
      if (peers.length === 0) return "-";
      return (
        <dl className="flex w-full flex-col">
          {peers.map((peer) => (
            <Row key={peer.id} className="group/metadata">
              <Link to={getObjectDetailsUrl(peer.__typename, peer.id)}>{peer.display_label}</Link>
              <FieldPopover row={row} />
            </Row>
          ))}
        </dl>
      );
    }
    const peer = mock.value as NodeCore | null;
    if (!peer) return "-";
    return <Link to={getObjectDetailsUrl(peer.__typename, peer.id)}>{peer.display_label}</Link>;
  }

  const attribute = (
    mock.value && typeof mock.value === "object"
      ? { ...NODE_FIELDS, ...mock.value }
      : { ...NODE_FIELDS, value: mock.value }
  ) as NodeAttributeWithMetadata;
  return <ObjectAttributeValue attributeSchema={schema} attributeData={attribute} />;
}

/** How a popover shows what devices get: not at all, or as a second card. */
export type GivenLayout = "none" | "cards";

function SectionCard({ title, rows }: { title: string; rows: TableRow[] }) {
  return (
    // rounded-lg instead of the card's rounded-2xl: it sits 4px inside the popover's rounded-xl.
    <Card role="region" aria-label={title} className="overflow-hidden rounded-lg">
      <CardHeader>
        <h3>{title}</h3>
      </CardHeader>
      <Table rows={rows} divider="card" />
    </Card>
  );
}

function PopoverSections({
  ownRows,
  given,
  layout,
}: {
  ownRows: TableRow[];
  given: Given | null;
  layout: GivenLayout;
}) {
  if (layout === "none" || !given) return <Table rows={ownRows} />;

  return (
    // p-1 under the popover's rounded-xl keeps the cards' rounded-lg concentric.
    <div className="flex flex-col gap-1 p-1">
      <SectionCard title="On this profile" rows={ownRows} />
      <SectionCard title="Given to devices" rows={givenRows(given)} />
    </div>
  );
}

/** The profile field's own metadata (stays on the profile), and per `layout` what devices get. */
export function FieldPopover({
  row,
  layout = "none",
  revealOnHover = true,
}: {
  row: ProfileRow;
  layout?: GivenLayout;
  revealOnHover?: boolean;
}) {
  return (
    <MetadataPopover label={`View ${row.label} metadata`} revealOnHover={revealOnHover}>
      <FieldPopoverContent row={row} layout={layout} />
    </MetadataPopover>
  );
}

function FieldPopoverContent({ row, layout }: { row: ProfileRow; layout: GivenLayout }) {
  const { own, given } = row.mock;
  const dateRows = useDateRows([{ verb: "Updated", at: own.updatedAt, by: own.updatedBy }]);
  const ownRows: TableRow[] = [
    ...dateRows,
    ownersRow(own.owners, "Inherited from the profile"),
    sourceRow(own.source),
  ];

  return (
    <div className="w-80 max-w-full">
      <PopoverHeader title={row.label} />
      <PopoverSections ownRows={ownRows} given={given} layout={layout} />
    </div>
  );
}

export function NodePopover({ layout = "none" }: { layout?: GivenLayout }) {
  return (
    <MetadataPopover label="View object metadata" revealOnHover={false}>
      <NodePopoverContent layout={layout} />
    </MetadataPopover>
  );
}

function NodePopoverContent({ layout }: { layout: GivenLayout }) {
  const dateRows = useDateRows([
    { verb: "Created", at: PROFILE_OWN.createdAt, by: PROFILE_OWN.createdBy },
    { verb: "Updated", at: PROFILE_OWN.updatedAt, by: PROFILE_OWN.updatedBy },
  ]);
  const ownRows: TableRow[] = [
    ...dateRows,
    ownersRow(PROFILE_OWN.owners, "Set on this object"),
    sourceRow(PROFILE_OWN.source),
  ];

  return (
    <div className="w-80 max-w-full">
      <PopoverSections ownRows={ownRows} given={DEVICE_GIVEN} layout={layout} />
    </div>
  );
}

export function DetailsCard({
  showExtra,
  onToggleExtra,
  children,
}: {
  showExtra: boolean;
  onToggleExtra: () => void;
  children: React.ReactNode;
}) {
  const { schema } = useSchema(PROFILE_KIND);
  const id = React.useId();
  const titleId = `${id}-title`;

  return (
    <Card role="region" aria-labelledby={titleId} data-testid="object-details">
      <CardHeader className="flex items-center justify-between gap-2">
        <h2 id={titleId} className="flex min-w-0 items-center gap-2 whitespace-nowrap">
          Details
        </h2>

        {schema && hasExtraFields(schema) && (
          <Button
            variant="ghost"
            size="sm"
            className="h-auto gap-1 pr-0 text-xs"
            onPress={onToggleExtra}
          >
            {showExtra ? <EyeOffIcon className="size-3.5" /> : <EyeIcon className="size-3.5" />}
            Extra
          </Button>
        )}
      </CardHeader>
      {children}
    </Card>
  );
}

/** The real tab bar, with Details pointing at this page so it shows as the active tab. */
function ProfileTabs({ schema }: { schema: ModelSchema }) {
  const { pathname } = useLocation();
  const relationshipsTabs = getRelationshipsVisibleInTab(schema.relationships ?? []);
  const isTaskTarget = isOfKind(TASK_TARGET, schema);

  return (
    <ScrollArea scrollX scrollY={false} scrollBarClassName="hidden" className="shrink-0">
      <nav aria-label="Tabs">
        <Row className="items-end gap-4 px-4" data-testid="object-details-tabs">
          <LinkTab to={pathname} scrollIntoViewOnActive>
            Details
          </LinkTab>
          {relationshipsTabs.map((tab) => (
            <RelationshipTab
              key={tab.name}
              objectKind={PROFILE_KIND}
              objectId={PROFILE_ID}
              relationshipSchema={tab}
            />
          ))}
          {isTaskTarget && <ObjectTaskTab objectKind={PROFILE_KIND} objectId={PROFILE_ID} />}
        </Row>
      </nav>
    </ScrollArea>
  );
}

/** A copy of the real details page frame, around the variant's main column. */
export function ProfilePage({
  nodePopover,
  children,
}: {
  nodePopover: React.ReactNode;
  children: React.ReactNode;
}) {
  const { schema } = useSchema(PROFILE_KIND);
  useTitle(`${PROFILE_NAME} details`);
  if (!schema) return <ErrorScreen message={`Schema ${PROFILE_KIND} not found.`} />;

  return (
    <Content.Card className="grow">
      <RequireObjectPermissions objectKind={PROFILE_KIND} loadingClassName="h-full">
        {({ permission }) => (
          <>
            <HeaderContainer>
              <h1 className="truncate font-bold text-xl">{PROFILE_NAME}</h1>
              <CopyToClipboardButton data={PROFILE_NAME} />
              {nodePopover}
              <RefreshButton className="ml-auto" queryKeys={[objectQueryKeys.all]} />
              <DetailsButtons
                schema={schema}
                objectDetailsData={OBJECT_DATA}
                permission={permission}
              />
              <ObjectDetailsMenu
                objectSchema={schema}
                objectData={OBJECT_DATA}
                permission={permission}
              />
            </HeaderContainer>

            <Col className="gap-0 overflow-auto p-1">
              <ProfileTabs schema={schema} />
              <Card variant="panel" className="overflow-auto">
                <DetailsLayout>
                  <DetailsLayout.Main>{children}</DetailsLayout.Main>
                  <DetailsLayout.Aside>
                    <ObjectProfilesGroupsCard
                      objectSchema={schema}
                      objectData={OBJECT_DATA}
                      permission={permission}
                    />
                    <ObjectActivitiesCard objectKind={PROFILE_KIND} objectId={PROFILE_ID} />
                  </DetailsLayout.Aside>
                </DetailsLayout>
              </Card>
            </Col>
          </>
        )}
      </RequireObjectPermissions>
    </Content.Card>
  );
}
