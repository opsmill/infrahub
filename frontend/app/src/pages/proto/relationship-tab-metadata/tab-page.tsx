import { Card } from "@infrahub/ui";

import { Col } from "@/shared/components/container";
import ErrorScreen from "@/shared/components/errors/error-screen";
import Content from "@/shared/components/layout/content";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { RelationshipsButtons } from "@/entities/nodes/object/ui/object-details/action-buttons/relationships-buttons";
import { ObjectDetailsHeader } from "@/entities/nodes/object/ui/object-details/object-details-header";
import { ObjectTableProvider } from "@/entities/nodes/object/ui/object-table/object-table-context";
import { useGetObject } from "@/entities/nodes/object/ui/queries/get-object.query";
import type { Permission } from "@/entities/permission/domain/model/permission";
import { RequireObjectPermissions } from "@/entities/permission/ui/require-object-permissions";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import type { Scenario } from "./data";
import { ScenarioProvider } from "./metadata";
import { ProtoRelationshipTable, type TabVariant } from "./relationship-table";
import { ProtoTabs } from "./tabs";

const DEFAULT_KIND = "InfraDevice";
const DEFAULT_ID = "18eef3ff-7e7c-3e4d-394f-c519cc26db2d";
const DEFAULT_RELATIONSHIP = "interfaces";

function RelationshipTab({
  objectSchema,
  objectId,
  relationshipName,
  permission,
  variant,
}: {
  objectSchema: ModelSchema;
  objectId: string;
  relationshipName: string;
  permission: Permission;
  variant: TabVariant;
}) {
  const { data: objectData, isPending, error } = useGetObject({ objectSchema, objectId });
  const definition = objectSchema.relationships?.find((r) => r.name === relationshipName);
  const { schema: peerSchema } = useSchema(definition?.peer);

  if (isPending) return <LoadingIndicator className="h-full" />;
  if (error) return <ErrorScreen message={error.message} />;
  if (!definition || !peerSchema)
    return <ErrorScreen message={`Relationship ${relationshipName} not found.`} />;

  return (
    <Col className="gap-0 overflow-auto p-1">
      <ProtoTabs
        objectSchema={objectSchema}
        objectData={objectData}
        relationshipName={relationshipName}
        withInfo={variant.relationship === "tab-button"}
      />
      <Card variant="panel" className="overflow-auto">
        <ObjectTableProvider schema={peerSchema}>
          <ProtoRelationshipTable
            variant={variant}
            parentKind={objectSchema.kind!}
            parentId={objectData.id}
            relationshipName={relationshipName}
            relationship={{
              label: getRelationshipLabel(definition, peerSchema),
              peerKind: peerSchema.kind!,
            }}
            relationshipSchema={peerSchema}
            toolbarEndActions={
              <RelationshipsButtons
                permission={permission}
                schema={objectSchema}
                objectDetailsData={objectData}
                relationshipName={relationshipName}
              />
            }
          />
        </ObjectTableProvider>
      </Card>
    </Col>
  );
}

export function TabPage({ variant, scenario }: { variant: TabVariant; scenario: Scenario }) {
  const params = new URLSearchParams(window.location.search);
  const objectKind = params.get("kind") ?? DEFAULT_KIND;
  const objectId = params.get("id") ?? DEFAULT_ID;
  const relationshipName = params.get("relationship") ?? DEFAULT_RELATIONSHIP;
  const { schema } = useSchema(objectKind);

  if (!schema) return <ErrorScreen message={`Schema ${objectKind} not found.`} />;

  return (
    <ScenarioProvider value={scenario}>
      <Content.Card className="grow">
        <RequireObjectPermissions objectKind={schema.kind!} loadingClassName="h-full">
          {({ permission }) => (
            <>
              <ObjectDetailsHeader
                objectSchema={schema}
                objectId={objectId}
                permission={permission}
              />
              <RelationshipTab
                objectSchema={schema}
                objectId={objectId}
                relationshipName={relationshipName}
                permission={permission}
                variant={variant}
              />
            </>
          )}
        </RequireObjectPermissions>
      </Content.Card>
    </ScenarioProvider>
  );
}
