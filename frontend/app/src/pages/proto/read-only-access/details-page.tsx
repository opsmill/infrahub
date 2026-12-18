import { Button, Card, CardHeader, Popover, PopoverTrigger, Tooltip } from "@infrahub/ui";
import { useQuery } from "@tanstack/react-query";
import { CheckIcon, ChevronDownIcon, EyeIcon, EyeOffIcon, LockIcon, XIcon } from "lucide-react";
import React from "react";
import { Button as AriaButton, DialogTrigger } from "react-aria-components";
import { toast } from "react-toastify";

import { graphqlClient } from "@/shared/api/graphql/client";
import { CopyToClipboardButton } from "@/shared/components/buttons/copy-to-clipboard-button";
import { RefreshButton } from "@/shared/components/buttons/refresh-button";
import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { FROM_RESOURCE_POOL_SUFFIX } from "@/shared/components/form/constants";
import Content from "@/shared/components/layout/content";
import { DetailsLayout } from "@/shared/components/layout/details-layout";
import { HeaderContainer } from "@/shared/components/layout/header-container";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Link } from "@/shared/components/ui/link";
import { classNames, sortByOrderWeight } from "@/shared/utils/common";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { ObjectAttributeValue } from "@/entities/nodes/getObjectItemDisplayValue";
import type {
  NodeAttributeWithMetadata,
  NodeObjectWithMetadata,
  NodeRelationshipManyWithMetadata,
  NodeRelationshipOneWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { getAttributesVisibleInDetailedView } from "@/entities/nodes/object/domain/rules/get-attributes-visible-in-detailed-view";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { hasExtraFields } from "@/entities/nodes/object/domain/rules/has-extra-fields";
import { isRelationshipVisibleInSummary } from "@/entities/nodes/object/domain/rules/is-relationship-visible-in-summary";
import { resolveRelationshipData } from "@/entities/nodes/object/domain/rules/resolve-relationship-data";
import { EditMetadataButton } from "@/entities/nodes/object/ui/metadata/edit-metadata-button";
import { DetailsButtons } from "@/entities/nodes/object/ui/object-details/action-buttons/details-buttons";
import { ObjectActivitiesCard } from "@/entities/nodes/object/ui/object-details/object-activities-card";
import { ExtraFieldIndicator } from "@/entities/nodes/object/ui/object-details/object-data-display/extra-field-indicator";
import { ObjectDetailsMenu } from "@/entities/nodes/object/ui/object-details/object-details-menu";
import { ObjectDetailsTabs } from "@/entities/nodes/object/ui/object-details/object-details-tabs";
import { ObjectProfilesGroupsCard } from "@/entities/nodes/object/ui/object-details/object-profiles-groups-card";
import { useGetNodeMetadata } from "@/entities/nodes/object/ui/queries/get-node-metadata.query";
import { useGetObject } from "@/entities/nodes/object/ui/queries/get-object.query";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import type { Permission, PermissionDecision } from "@/entities/permission/domain/model/permission";
import { RequireObjectPermissions } from "@/entities/permission/ui/require-object-permissions";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";
import { FieldSchemaIcon } from "@/entities/schema/ui/field-schema-icon";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import { SchemaViewerModal } from "@/entities/schema/ui/schema-viewer-modal";

import type { Ownership, Source } from "../metadata-popover/data";
import { ownersRow, sourceRow, Table, useDateRows } from "../metadata-popover/popover-content";
import { MetadataPopover } from "../metadata-popover/shared";
import {
  type Access,
  type AccessScenario,
  type Decision,
  fieldOwnership,
  NODE_OWNERSHIP,
  resolveAccess,
} from "./access";

export type Variant = "value" | "explain" | "where" | "reason-then-all";

const DEFAULT_KIND = "InfraDevice";
const DEFAULT_NAME = "atl1-core1";
const NODE_SOURCE: Source = {
  id: "repo-edge",
  label: "infrahub-demo-edge-configuration-and-topology",
  kind: "repository",
};

const ProtoContext = React.createContext<{
  variant: Variant;
  scenario: AccessScenario;
  objectLabel: string;
} | null>(null);

function useProto() {
  const value = React.use(ProtoContext);
  if (!value) throw new Error("Prototype context is missing");
  return value;
}

function useAccess(decision: Decision, subject: string): Access {
  const { currentBranch } = useCurrentBranch();
  return resolveAccess({ decision, subject, isDefaultBranch: !!currentBranch.is_default });
}

function useNodeAccess() {
  const { scenario } = useProto();
  return useAccess(scenario.node, "this object");
}

function toPermissionDecision(access: Access): PermissionDecision {
  return access.canEdit ? { isAllowed: true } : { isAllowed: false, message: access.message };
}

const onEditPrototype = () =>
  toast(
    <Alert
      type={ALERT_TYPES.INFO}
      message="Prototype: the edit Sheet is not part of this exploration."
    />,
    { toastId: "proto-read-only-edit" }
  );

// ---------------------------------------------------------------------------
// Markers

function AccessLock({ access, className }: { access: Access; className?: string }) {
  if (access.canEdit) return null;
  return (
    <Tooltip message={access.message} nonInteractiveTrigger>
      <span
        role="img"
        aria-label={access.message}
        className={classNames("inline-flex shrink-0 text-foreground-muted", className)}
      >
        <LockIcon aria-hidden="true" className="size-3.5" />
      </span>
    </Tooltip>
  );
}

function accessLabel(access: Access) {
  if (access.canEdit) return "Can edit";
  switch (access.reason) {
    case "denied":
      return "Read only";
    case "branch-only":
      return "Edit only in a branch";
    case "default-only":
      return "Edit only in the default branch";
  }
}

/** The lock is a button that opens the reason, so touch and keyboard users can read it. */
function LockPopover({ field, children }: { field: FieldView; children: React.ReactNode }) {
  if (field.access.canEdit) return null;

  return (
    <PopoverTrigger>
      <Button
        size="xs"
        shape="circle"
        variant="ghost"
        className="text-foreground-muted"
        aria-label={`Why can't I edit ${field.label}?`}
      >
        <LockIcon aria-hidden="true" className="size-3.5" />
      </Button>
      <Popover className="w-72 text-xs">{children}</Popover>
    </PopoverTrigger>
  );
}

/** The reason the lock is shown, and what to do to edit the field. */
function ReasonBlock({ field }: { field: FieldView }) {
  const { access } = field;
  if (access.canEdit) return null;

  switch (access.reason) {
    case "denied":
      return (
        <div className="flex flex-col gap-1 p-3">
          <div className="font-semibold">{accessLabel(access)}</div>
          <p className="text-foreground-muted">{access.message}</p>
        </div>
      );
    case "branch-only":
      return (
        <div className="flex flex-col gap-1 p-3">
          <div className="font-semibold">{accessLabel(access)}</div>
          <p className="text-foreground-muted">
            You can edit {field.label} in any branch except the default branch. Switch to a branch
            from the branch selector to edit it.
          </p>
        </div>
      );
    case "default-only":
      return (
        <div className="flex flex-col gap-1 p-3">
          <div className="font-semibold">{accessLabel(access)}</div>
          <p className="text-foreground-muted">
            You can edit {field.label} only in the default branch. Switch to it from the branch
            selector to edit it.
          </p>
        </div>
      );
  }
}

function ExplainContent({ field }: { field: FieldView }) {
  if (field.access.canEdit) return null;

  return (
    <div>
      <ReasonBlock field={field} />
      {field.access.reason === "denied" && (
        <div className="border-border-strong border-t">
          <Table rows={[ownersRow(field.ownership, "field")]} />
        </div>
      )}
    </div>
  );
}

function YesNo({ isAllowed }: { isAllowed: boolean }) {
  return isAllowed ? (
    <span className="flex items-center gap-1">
      <CheckIcon aria-hidden="true" className="size-3.5" />
      Yes
    </span>
  ) : (
    <span className="flex items-center gap-1 text-foreground-muted">
      <XIcon aria-hidden="true" className="size-3.5" />
      No
    </span>
  );
}

/** What the user can do with the field, on each kind of branch. */
function PermissionsTable({ field }: { field: FieldView }) {
  const { currentBranch } = useCurrentBranch();
  const isDefaultBranch = !!currentBranch.is_default;
  const { decision } = field;
  const current = (isCurrent: boolean) => (isCurrent ? " (current)" : "");

  return (
    <Table
      rows={[
        { name: "Read", value: <YesNo isAllowed /> },
        {
          name: `Edit in the default branch${current(isDefaultBranch)}`,
          value: <YesNo isAllowed={decision === "ALLOW" || decision === "ALLOW_DEFAULT"} />,
        },
        {
          name: `Edit in other branches${current(!isDefaultBranch)}`,
          value: <YesNo isAllowed={decision === "ALLOW" || decision === "ALLOW_OTHER"} />,
        },
      ]}
    />
  );
}

function WhereContent({ field }: { field: FieldView }) {
  return (
    <div>
      <div className="border-border-strong border-b p-2 pl-3 font-semibold">
        Your access to {field.label}
      </div>
      <PermissionsTable field={field} />
    </div>
  );
}

/** The reason first; the full permissions open under it on request. */
function ReasonThenPermissionsContent({ field }: { field: FieldView }) {
  const [isOpen, setIsOpen] = React.useState(false);
  const permissionsId = React.useId();

  return (
    <div>
      <ReasonBlock field={field} />
      <div className="border-border-strong border-t p-1">
        <button
          type="button"
          aria-expanded={isOpen}
          aria-controls={permissionsId}
          onClick={() => setIsOpen((open) => !open)}
          className="flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-foreground-muted transition-colors duration-150 ease-out hover:bg-border focus-visible:outline-2 focus-visible:outline-ring"
        >
          All permissions
          <ChevronDownIcon
            aria-hidden="true"
            className={classNames(
              "size-3.5 shrink-0 transition-transform duration-150 ease-out motion-reduce:transition-none",
              isOpen && "rotate-180"
            )}
          />
        </button>
      </div>
      <div id={permissionsId} hidden={!isOpen} className="border-border-strong border-t">
        <PermissionsTable field={field} />
      </div>
    </div>
  );
}

/** What sits after the value, before the metadata button. */
function RowMarker({ field }: { field: FieldView }) {
  const { variant } = useProto();

  switch (variant) {
    case "value":
      return <AccessLock access={field.access} />;
    case "explain":
      return (
        <LockPopover field={field}>
          <ExplainContent field={field} />
        </LockPopover>
      );
    case "where":
      return (
        <LockPopover field={field}>
          <WhereContent field={field} />
        </LockPopover>
      );
    case "reason-then-all":
      return (
        <LockPopover field={field}>
          <ReasonThenPermissionsContent field={field} />
        </LockPopover>
      );
  }
}

// ---------------------------------------------------------------------------
// Popovers

type FieldView = {
  label: string;
  hasManyPeers: boolean;
  ownership: Ownership;
  updatedAt: string | null;
  decision: Decision;
  access: Access;
};

function FieldPopoverContent({ field }: { field: FieldView }) {
  const dateRows = useDateRows(
    field.hasManyPeers ? [] : [{ verb: "Updated", at: field.updatedAt }]
  );
  const rows = [
    ...dateRows,
    ownersRow(field.ownership, "field"),
    ...(field.hasManyPeers ? [] : [sourceRow(null)]),
  ];

  return (
    <div className="w-80 max-w-full">
      <div className="flex items-center justify-between gap-4 border-border-strong border-b p-1 pl-2">
        <div className="truncate font-semibold text-xs">{field.label}</div>
        <EditMetadataButton
          onPress={onEditPrototype}
          permission={toPermissionDecision(field.access)}
        />
      </div>
      <Table rows={rows} />
    </div>
  );
}

function FieldPopover({ field }: { field: FieldView }) {
  return (
    <MetadataPopover label={`View ${field.label} metadata`}>
      <FieldPopoverContent field={field} />
    </MetadataPopover>
  );
}

function NodePopover({ objectKind, objectId }: { objectKind: string; objectId: string }) {
  return (
    <MetadataPopover label="View object metadata" revealOnHover={false}>
      <NodePopoverBody objectKind={objectKind} objectId={objectId} />
    </MetadataPopover>
  );
}

function NodePopoverBody({ objectKind, objectId }: { objectKind: string; objectId: string }) {
  const { data, isPending, error } = useGetNodeMetadata({ objectKind, objectId });
  const dateRows = useDateRows([
    {
      verb: "Created",
      at: data?.created_at ?? null,
      by: data?.created_by ? getNodeLabel(data.created_by) : null,
    },
    {
      verb: "Updated",
      at: data?.updated_at ?? null,
      by: data?.updated_by ? getNodeLabel(data.updated_by) : null,
    },
  ]);

  if (isPending) return <LoadingIndicator className="h-36 w-50" />;
  if (error) return <ErrorScreen className="p-4" message={error.message} />;

  return (
    <div className="w-80 max-w-full">
      <Table rows={[...dateRows, ownersRow(NODE_OWNERSHIP, "node"), sourceRow(NODE_SOURCE)]} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Rows

/** Copy of the details row. */
function DataRow({
  value,
  objectKind,
  fieldSchema,
}: {
  fieldSchema: AttributeSchema | RelationshipSchema;
  value: React.ReactNode;
  objectKind: string;
}) {
  const { schema } = useSchema(objectKind);
  const isRelationship = isRelationshipSchema(fieldSchema);
  const { schema: peerSchema } = useSchema(isRelationship ? fieldSchema.peer : undefined);
  const fieldName = isRelationship
    ? getRelationshipLabel(fieldSchema, peerSchema)
    : (fieldSchema.label ?? fieldSchema.name);
  const defaultTab = isRelationship ? "relationships" : "attributes";

  return (
    <div className="group/metadata grid grid-cols-detail-row gap-4 px-3 py-2 text-sm">
      <dt className="flex h-8 min-w-0 items-center gap-1.5 font-medium text-foreground-muted">
        {schema ? (
          <DialogTrigger>
            <AriaButton className="group flex min-w-0 cursor-pointer items-center gap-1.5 data-hovered:text-custom-blue-700">
              <FieldSchemaIcon fieldSchema={fieldSchema} />
              <span className="truncate">{fieldName}</span>
              <Icon icon="mdi:code-json" className="invisible shrink-0 group-hover:visible" />
            </AriaButton>
            <SchemaViewerModal
              schema={schema}
              defaultTab={defaultTab}
              targetField={fieldSchema.name}
            />
          </DialogTrigger>
        ) : (
          <Row className="min-w-0 gap-1.5">
            <FieldSchemaIcon fieldSchema={fieldSchema} />
            <span className="truncate">{fieldName}</span>
          </Row>
        )}
      </dt>
      <dd className="flex items-center gap-2 text-foreground">{value}</dd>
    </div>
  );
}

function AttributeRow({
  schema,
  data,
  objectKind,
  index,
}: {
  schema: AttributeSchema;
  data: NodeAttributeWithMetadata;
  objectKind: string;
  index: number;
}) {
  const { scenario } = useProto();
  const label = schema.label ?? schema.name;
  const decision = scenario.field(index);
  const access = useAccess(decision, label);
  const field: FieldView = {
    label,
    hasManyPeers: false,
    ownership: fieldOwnership(index),
    decision,
    updatedAt: data.updated_at ?? null,
    access,
  };

  return (
    <DataRow
      fieldSchema={schema}
      objectKind={objectKind}
      value={
        <>
          <ObjectAttributeValue attributeSchema={schema} attributeData={data} />
          <RowMarker field={field} />
          <FieldPopover field={field} />
          {schema.display === "extra" && <ExtraFieldIndicator className="ml-auto" />}
        </>
      }
    />
  );
}

function RelationshipOneRow({
  schema,
  data,
  objectKind,
  index,
}: {
  schema: RelationshipSchema;
  data: NodeRelationshipOneWithMetadata;
  objectKind: string;
  index: number;
}) {
  const { scenario } = useProto();
  const label = schema.label ?? schema.name;
  const decision = scenario.field(index);
  const access = useAccess(decision, label);
  const node = data.node;
  const field: FieldView = {
    label,
    hasManyPeers: false,
    ownership: fieldOwnership(index),
    decision,
    updatedAt: data.properties?.updated_at ?? null,
    access,
  };

  return (
    <DataRow
      fieldSchema={schema}
      objectKind={objectKind}
      value={
        <>
          {node ? (
            <Link to={getObjectDetailsUrl(node.__typename, node.id)}>{getNodeLabel(node)}</Link>
          ) : (
            "-"
          )}
          <RowMarker field={field} />
          <FieldPopover field={field} />
          {schema.display === "extra" && <ExtraFieldIndicator className="ml-auto" />}
        </>
      }
    />
  );
}

function RelationshipManyRow({
  schema,
  data,
  objectKind,
  index,
}: {
  schema: RelationshipSchema;
  data: NodeRelationshipManyWithMetadata;
  objectKind: string;
  index: number;
}) {
  const { scenario } = useProto();
  const label = schema.label ?? schema.name;
  const decision = scenario.field(index);
  const access = useAccess(decision, label);
  const field: FieldView = {
    label,
    hasManyPeers: true,
    ownership: fieldOwnership(index),
    decision,
    updatedAt: null,
    access,
  };

  return (
    <DataRow
      fieldSchema={schema}
      objectKind={objectKind}
      value={
        <>
          {data.edges.length === 0 ? (
            "-"
          ) : (
            <dl className="flex flex-col">
              {data.edges.map(({ node }) =>
                node ? (
                  <Row key={node.id}>
                    <Link to={getObjectDetailsUrl(node.__typename, node.id)}>
                      {getNodeLabel(node)}
                    </Link>
                  </Row>
                ) : null
              )}
            </dl>
          )}
          <RowMarker field={field} />
          <FieldPopover field={field} />
          {schema.display === "extra" && <ExtraFieldIndicator className="ml-auto" />}
        </>
      }
    />
  );
}

// ---------------------------------------------------------------------------
// Details card

function useVisibleFields(objectSchema: ModelSchema) {
  const attributes = getAttributesVisibleInDetailedView(objectSchema.attributes ?? []);
  const relationships = (objectSchema.relationships ?? []).filter(isRelationshipVisibleInSummary);
  return sortByOrderWeight([...attributes, ...relationships]);
}

function FieldRow({
  field,
  index,
  objectSchema,
  objectData,
}: {
  field: AttributeSchema | RelationshipSchema;
  index: number;
  objectSchema: ModelSchema;
  objectData: NodeObjectWithMetadata;
}) {
  const objectKind = objectSchema.kind!;
  if (!objectData[field.name]) return null;

  if (isRelationshipSchema(field)) {
    const relationshipData = resolveRelationshipData({
      relationshipName: field.name,
      objectSchema,
      objectData,
    });
    return field.cardinality === "one" ? (
      <RelationshipOneRow
        schema={field}
        data={relationshipData as NodeRelationshipOneWithMetadata}
        objectKind={objectKind}
        index={index}
      />
    ) : (
      <RelationshipManyRow
        schema={field}
        data={relationshipData as NodeRelationshipManyWithMetadata}
        objectKind={objectKind}
        index={index}
      />
    );
  }

  const poolRelationship = objectSchema.relationships?.find(
    (relationship) => relationship.name === field.name + FROM_RESOURCE_POOL_SUFFIX
  );
  const poolData = objectData[field.name + FROM_RESOURCE_POOL_SUFFIX] as
    | NodeRelationshipOneWithMetadata
    | undefined;
  if (poolRelationship && poolData?.node) {
    return (
      <RelationshipOneRow
        schema={{ ...poolRelationship, label: field.label }}
        data={poolData}
        objectKind={objectKind}
        index={index}
      />
    );
  }

  return (
    <AttributeRow
      schema={field}
      data={objectData[field.name] as NodeAttributeWithMetadata}
      objectKind={objectKind}
      index={index}
    />
  );
}

/** Each visible field with its position in the schema order, which the access scenario reads. */
function useFieldEntries(objectSchema: ModelSchema, showExtra: boolean) {
  return useVisibleFields(objectSchema)
    .map((field, index) => ({ field, index }))
    .filter(({ field }) => showExtra || field.display !== "extra");
}

function DataDisplay({
  objectSchema,
  objectData,
  showExtra,
}: {
  objectSchema: ModelSchema;
  objectData: NodeObjectWithMetadata;
  showExtra: boolean;
}) {
  const entries = useFieldEntries(objectSchema, showExtra);

  return (
    <div className="divide-y">
      {entries.map(({ field, index }) => (
        <FieldRow
          key={field.name}
          field={field}
          index={index}
          objectSchema={objectSchema}
          objectData={objectData}
        />
      ))}
    </div>
  );
}

function DetailsCard({
  objectSchema,
  objectData,
}: {
  objectSchema: ModelSchema;
  objectData: NodeObjectWithMetadata;
}) {
  const [showExtra, setShowExtra] = React.useState(false);

  return (
    <Card role="region" aria-label="Details">
      <CardHeader className="flex items-center justify-between gap-2">
        <h2 className="flex min-w-0 items-center gap-2 whitespace-nowrap">Details</h2>
        <div className="flex items-center gap-3">
          {hasExtraFields(objectSchema) && (
            <Button
              variant="ghost"
              size="sm"
              className="h-auto gap-1 pr-0 text-xs"
              onPress={() => setShowExtra((prev) => !prev)}
            >
              {showExtra ? <EyeOffIcon className="size-3.5" /> : <EyeIcon className="size-3.5" />}
              Extra
            </Button>
          )}
        </div>
      </CardHeader>
      <DataDisplay objectSchema={objectSchema} objectData={objectData} showExtra={showExtra} />
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Page

function DetailsBody({
  objectSchema,
  objectId,
  permission,
}: {
  objectSchema: ModelSchema;
  objectId: string;
  permission: Permission;
}) {
  const { data: objectData, isPending, error } = useGetObject({ objectSchema, objectId });
  const nodeAccess = useNodeAccess();

  if (isPending) return <LoadingIndicator className="h-full" />;
  if (error) return <ErrorScreen message={error.message} />;

  const pagePermission: Permission = { ...permission, update: toPermissionDecision(nodeAccess) };

  return (
    <>
      <HeaderContainer>
        <h1 className="truncate font-bold text-xl">{getNodeLabel(objectData)}</h1>
        <CopyToClipboardButton data={getNodeLabel(objectData)} />
        <NodePopover objectKind={objectSchema.kind!} objectId={objectId} />
        <RefreshButton className="ml-auto" queryKeys={[objectQueryKeys.all]} />
        <DetailsButtons
          schema={objectSchema}
          objectDetailsData={objectData}
          permission={pagePermission}
        />
        <ObjectDetailsMenu
          objectSchema={objectSchema}
          objectData={objectData}
          permission={pagePermission}
        />
      </HeaderContainer>

      <div className="flex flex-col gap-0 overflow-auto p-1">
        <ObjectDetailsTabs objectSchema={objectSchema} objectData={objectData} />
        <Card variant="panel" className="overflow-auto">
          <DetailsLayout>
            <DetailsLayout.Main>
              <DetailsCard objectSchema={objectSchema} objectData={objectData} />
            </DetailsLayout.Main>
            <DetailsLayout.Aside>
              <ObjectProfilesGroupsCard
                objectSchema={objectSchema}
                objectData={objectData}
                permission={pagePermission}
              />
              <ObjectActivitiesCard objectKind={objectData.__typename} objectId={objectData.id} />
            </DetailsLayout.Aside>
          </DetailsLayout>
        </Card>
      </div>
    </>
  );
}

/** The demo device is found by name, because its id changes each time the demo data is loaded. */
function useDefaultObjectId({ isEnabled }: { isEnabled: boolean }) {
  const { currentBranch } = useCurrentBranch();
  return useQuery({
    queryKey: ["proto-read-only-access", currentBranch.name],
    queryFn: async () => {
      const result = await graphqlClient.query<{
        [DEFAULT_KIND]: { edges: Array<{ node: { id: string } }> };
      }>({
        query: `query { ${DEFAULT_KIND}(name__value: "${DEFAULT_NAME}") { edges { node { id } } } }`,
        context: { branch: currentBranch.name },
      });
      return result.data?.[DEFAULT_KIND]?.edges[0]?.node.id ?? null;
    },
    enabled: isEnabled,
  });
}

export function DetailsPage({ variant, scenario }: { variant: Variant; scenario: AccessScenario }) {
  const params = new URLSearchParams(window.location.search);
  const objectKind = params.get("kind") ?? DEFAULT_KIND;
  const idParam = params.get("id");
  const defaultObjectId = useDefaultObjectId({ isEnabled: !idParam });
  const objectId = idParam ?? defaultObjectId.data;
  const { schema } = useSchema(objectKind);

  if (!schema) return <ErrorScreen message={`Schema ${objectKind} not found.`} />;
  if (!objectId) {
    if (defaultObjectId.isPending) return <LoadingIndicator className="p-4" />;
    return <ErrorScreen message={`${DEFAULT_KIND} ${DEFAULT_NAME} not found.`} />;
  }

  return (
    <ProtoContext value={{ variant, scenario, objectLabel: schema.label ?? schema.name }}>
      <Content.Card className="grow">
        <RequireObjectPermissions objectKind={schema.kind!} loadingClassName="h-full">
          {({ permission }) => (
            <DetailsBody objectSchema={schema} objectId={objectId} permission={permission} />
          )}
        </RequireObjectPermissions>
      </Content.Card>
    </ProtoContext>
  );
}
