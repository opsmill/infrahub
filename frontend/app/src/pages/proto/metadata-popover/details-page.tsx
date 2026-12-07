import { Button, Card, CardHeader } from "@infrahub/ui";
import { EyeIcon, EyeOffIcon } from "lucide-react";
import React from "react";
import { toast } from "react-toastify";

import { CopyToClipboardButton } from "@/shared/components/buttons/copy-to-clipboard-button";
import { RefreshButton } from "@/shared/components/buttons/refresh-button";
import { Row } from "@/shared/components/container";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { FROM_RESOURCE_POOL_SUFFIX } from "@/shared/components/form/constants";
import Content from "@/shared/components/layout/content";
import { DetailsLayout } from "@/shared/components/layout/details-layout";
import { HeaderContainer } from "@/shared/components/layout/header-container";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Link } from "@/shared/components/ui/link";
import { sortByOrderWeight } from "@/shared/utils/common";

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
import { DetailsButtons } from "@/entities/nodes/object/ui/object-details/action-buttons/details-buttons";
import { ObjectActivitiesCard } from "@/entities/nodes/object/ui/object-details/object-activities-card";
import { ExtraFieldIndicator } from "@/entities/nodes/object/ui/object-details/object-data-display/extra-field-indicator";
import { ObjectDataRow } from "@/entities/nodes/object/ui/object-details/object-data-display/object-data-row";
import { ObjectDetailsMenu } from "@/entities/nodes/object/ui/object-details/object-details-menu";
import { ObjectDetailsTabs } from "@/entities/nodes/object/ui/object-details/object-details-tabs";
import { ObjectProfilesGroupsCard } from "@/entities/nodes/object/ui/object-details/object-profiles-groups-card";
import { useGetNodeMetadata } from "@/entities/nodes/object/ui/queries/get-node-metadata.query";
import { useGetObject } from "@/entities/nodes/object/ui/queries/get-object.query";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import type { Permission } from "@/entities/permission/domain/model/permission";
import { RequireObjectPermissions } from "@/entities/permission/ui/require-object-permissions";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { type FieldInfo, LINK_UPDATED_BY, type NodeInfo, type Scenario } from "./data";
import { MetadataPopover } from "./shared";

export interface PopoverParts {
  Field: (props: { field: FieldInfo; onEdit: () => void }) => React.ReactNode;
  Node: (props: { node: NodeInfo }) => React.ReactNode;
}

const DEFAULT_KIND = "InfraDevice";
const DEFAULT_ID = "18eef3ff-7e7c-3e4d-394f-c519cc26db2d";

const PartsContext = React.createContext<{ parts: PopoverParts; scenario: Scenario } | null>(null);

function usePrototype() {
  const value = React.use(PartsContext);
  if (!value) throw new Error("Prototype context is missing");
  return value;
}

function useParts() {
  return usePrototype().parts;
}

const onEditPrototype = () =>
  toast(
    <Alert
      type={ALERT_TYPES.INFO}
      message="Prototype: the edit Sheet is not part of this exploration."
    />,
    { toastId: "proto-metadata-edit" }
  );

function useFieldInfo(
  label: string,
  index: number,
  updatedAt: string | null | undefined
): FieldInfo {
  const { ownership, source } = usePrototype().scenario.field(index);
  return { label, hasManyPeers: false, ownership, source, updatedAt: updatedAt ?? null };
}

function FieldPopover({ field }: { field: FieldInfo }) {
  const parts = useParts();
  return (
    <MetadataPopover label={`View ${field.label} metadata`}>
      <parts.Field field={field} onEdit={onEditPrototype} />
    </MetadataPopover>
  );
}

function NodePopover({ objectKind, objectId }: { objectKind: string; objectId: string }) {
  const parts = useParts();
  return (
    <MetadataPopover label="View node metadata" revealOnHover={false}>
      <NodePopoverBody parts={parts} objectKind={objectKind} objectId={objectId} />
    </MetadataPopover>
  );
}

function NodePopoverBody({
  parts,
  objectKind,
  objectId,
}: {
  parts: PopoverParts;
  objectKind: string;
  objectId: string;
}) {
  const { data, isPending, error } = useGetNodeMetadata({ objectKind, objectId });
  const { scenario } = usePrototype();

  if (isPending) return <LoadingIndicator className="h-36 w-50" />;
  if (error) return <ErrorScreen className="p-4" message={error.message} />;

  return (
    <parts.Node
      node={{
        ownership: scenario.node.ownership,
        source: scenario.node.source,
        createdAt: data?.created_at ?? null,
        createdBy: data?.created_by ? getNodeLabel(data.created_by) : null,
        updatedAt: data?.updated_at ?? null,
        updatedBy: data?.updated_by ? getNodeLabel(data.updated_by) : null,
      }}
    />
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
  const label = schema.label ?? schema.name;
  const field = useFieldInfo(label, index, data.updated_at);
  return (
    <ObjectDataRow
      className="group/metadata"
      fieldSchema={schema}
      objectKind={objectKind}
      value={
        <>
          <ObjectAttributeValue attributeSchema={schema} attributeData={data} />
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
  const { scenario } = usePrototype();
  const label = schema.label ?? schema.name;
  const node = data.node;
  const { ownership, source } = scenario.field(index);
  const updatedAt = data.properties?.updated_at ?? null;
  const field: FieldInfo = {
    label,
    hasManyPeers: false,
    ownership,
    source,
    updatedAt,
    updatedBy: updatedAt ? LINK_UPDATED_BY : null,
  };

  return (
    <ObjectDataRow
      className="group/metadata"
      fieldSchema={schema}
      objectKind={objectKind}
      value={
        <>
          {node ? (
            <Link to={getObjectDetailsUrl(node.__typename, node.id)}>{getNodeLabel(node)}</Link>
          ) : (
            "-"
          )}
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
  const { scenario } = usePrototype();
  const label = schema.label ?? schema.name;
  const { ownership } = scenario.field(index);
  const field: FieldInfo = { label, hasManyPeers: true, ownership, source: null, updatedAt: null };

  return (
    <ObjectDataRow
      className="group/metadata"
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
          <FieldPopover field={field} />
          {schema.display === "extra" && <ExtraFieldIndicator className="ml-auto" />}
        </>
      }
    />
  );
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
  const attributes = getAttributesVisibleInDetailedView(objectSchema.attributes ?? []);
  const relationships = (objectSchema.relationships ?? []).filter(isRelationshipVisibleInSummary);
  const allFields = sortByOrderWeight([...attributes, ...relationships]);
  const fields = showExtra ? allFields : allFields.filter((field) => field.display !== "extra");
  const objectKind = objectSchema.kind!;

  return (
    <div className="divide-y">
      {fields.map((field, index) => {
        const fieldData = objectData[field.name];
        if (!fieldData) return null;

        if (isRelationshipSchema(field)) {
          const relationshipData = resolveRelationshipData({
            relationshipName: field.name,
            objectSchema,
            objectData,
          });
          return field.cardinality === "one" ? (
            <RelationshipOneRow
              key={field.name}
              schema={field}
              data={relationshipData as NodeRelationshipOneWithMetadata}
              objectKind={objectKind}
              index={index}
            />
          ) : (
            <RelationshipManyRow
              key={field.name}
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
              key={field.name}
              schema={{ ...poolRelationship, label: field.label }}
              data={poolData}
              objectKind={objectKind}
              index={index}
            />
          );
        }

        return (
          <AttributeRow
            key={field.name}
            schema={field}
            data={fieldData as NodeAttributeWithMetadata}
            objectKind={objectKind}
            index={index}
          />
        );
      })}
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
      </CardHeader>
      <DataDisplay objectSchema={objectSchema} objectData={objectData} showExtra={showExtra} />
    </Card>
  );
}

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

  if (isPending) return <LoadingIndicator className="h-full" />;
  if (error) return <ErrorScreen message={error.message} />;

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
          permission={permission}
        />
        <ObjectDetailsMenu
          objectSchema={objectSchema}
          objectData={objectData}
          permission={permission}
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
                permission={permission}
              />
              <ObjectActivitiesCard objectKind={objectData.__typename} objectId={objectData.id} />
            </DetailsLayout.Aside>
          </DetailsLayout>
        </Card>
      </div>
    </>
  );
}

export function DetailsPage({ parts, scenario }: { parts: PopoverParts; scenario: Scenario }) {
  const params = new URLSearchParams(window.location.search);
  const objectKind = params.get("kind") ?? DEFAULT_KIND;
  const objectId = params.get("id") ?? DEFAULT_ID;
  const { schema } = useSchema(objectKind);

  if (!schema) return <ErrorScreen message={`Schema ${objectKind} not found.`} />;

  return (
    <PartsContext value={{ parts, scenario }}>
      <Content.Card className="grow">
        <RequireObjectPermissions objectKind={schema.kind!} loadingClassName="h-full">
          {({ permission }) => (
            <DetailsBody objectSchema={schema} objectId={objectId} permission={permission} />
          )}
        </RequireObjectPermissions>
      </Content.Card>
    </PartsContext>
  );
}
