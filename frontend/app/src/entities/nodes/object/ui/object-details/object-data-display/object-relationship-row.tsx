import { LockIcon } from "lucide-react";

import { Row } from "@/shared/components/container";
import { HOVER_REVEAL_AREA } from "@/shared/components/display/hover-reveal";
import { Link } from "@/shared/components/ui/link";

import type {
  NodeObjectWithMetadata,
  NodeRelationshipManyWithMetadata,
  NodeRelationshipOneWithMetadata,
  NodeRelationshipWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { FieldMetadata } from "@/entities/nodes/object/ui/metadata/field-metadata";
import { FieldMetadataPopover } from "@/entities/nodes/object/ui/metadata/field-metadata-popover";
import { RelationshipMetadataList } from "@/entities/nodes/object/ui/metadata/relationship-metadata-list";
import { ExtraFieldIndicator } from "@/entities/nodes/object/ui/object-details/object-data-display/extra-field-indicator";
import { ObjectDataRow } from "@/entities/nodes/object/ui/object-details/object-data-display/object-data-row";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import type { Permission } from "@/entities/permission/domain/model/permission";
import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";

interface ObjectRelationshipRowProps {
  objectData: NodeObjectWithMetadata;
  relationshipSchema: RelationshipSchema;
  relationshipData: NodeRelationshipWithMetadata;
  permission: Permission;
}

export function ObjectRelationshipRow({
  objectData,
  relationshipSchema,
  relationshipData,
  permission,
}: ObjectRelationshipRowProps) {
  if (relationshipSchema.cardinality === "one") {
    return (
      <RelationshipOneRow
        objectData={objectData}
        relationshipSchema={relationshipSchema}
        relationshipData={relationshipData as NodeRelationshipOneWithMetadata}
        permission={permission}
      />
    );
  }

  return (
    <RelationshipManyRow
      relationshipData={relationshipData as NodeRelationshipManyWithMetadata}
      relationshipSchema={relationshipSchema}
      objectKind={objectData.__typename}
    />
  );
}

interface RelationshipOneRowProps {
  objectData: NodeObjectWithMetadata;
  relationshipSchema: RelationshipSchema;
  relationshipData: NodeRelationshipOneWithMetadata;
  permission: Permission;
}

function RelationshipOneRow({
  objectData,
  relationshipSchema,
  relationshipData,
  permission,
}: RelationshipOneRowProps) {
  const relatedNode = relationshipData.node;
  const relationshipProperties = relationshipData.properties;

  return (
    <ObjectDataRow
      className={HOVER_REVEAL_AREA}
      fieldSchema={relationshipSchema}
      objectKind={objectData.__typename}
      value={
        <>
          {relatedNode ? (
            <Link to={getObjectDetailsUrl(relatedNode.__typename, relatedNode.id)}>
              {getNodeLabel(relatedNode)}
            </Link>
          ) : (
            "-"
          )}

          {relationshipProperties && (
            <FieldMetadata
              objectData={objectData}
              fieldSchema={relationshipSchema}
              metadata={relationshipProperties}
              permission={permission}
            >
              <RelationshipMetadataList metadata={relationshipProperties} />
            </FieldMetadata>
          )}

          {relationshipSchema.display === "extra" && <ExtraFieldIndicator className="ml-auto" />}
        </>
      }
    />
  );
}

interface RelationshipManyRowProps {
  relationshipData: NodeRelationshipManyWithMetadata;
  relationshipSchema: RelationshipSchema;
  objectKind: string;
}

function RelationshipManyRow({
  relationshipData,
  relationshipSchema,
  objectKind,
}: RelationshipManyRowProps) {
  const relatedNodeEdges = relationshipData.edges;
  const isExtraField = relationshipSchema.display === "extra";

  if (relatedNodeEdges.length === 0) {
    return (
      <ObjectDataRow
        fieldSchema={relationshipSchema}
        objectKind={objectKind}
        value={<>-{isExtraField && <ExtraFieldIndicator className="ml-auto" />}</>}
      />
    );
  }

  return (
    <ObjectDataRow
      fieldSchema={relationshipSchema}
      objectKind={objectKind}
      value={
        <>
          <dl className="flex w-full flex-col">
            {relatedNodeEdges.map((edge) => {
              const relatedNode = edge.node;
              const edgeProperties = edge.properties;

              if (!relatedNode) return null;

              return (
                <Row key={relatedNode.id} className={HOVER_REVEAL_AREA}>
                  <Link to={getObjectDetailsUrl(relatedNode.__typename, relatedNode.id)}>
                    {getNodeLabel(relatedNode)}
                  </Link>

                  {edgeProperties && (
                    <>
                      {edgeProperties.is_protected && (
                        <LockIcon className="size-3.5 text-foreground-muted" />
                      )}
                      <FieldMetadataPopover revealOnHover>
                        <RelationshipMetadataList metadata={edgeProperties} />
                      </FieldMetadataPopover>
                    </>
                  )}
                </Row>
              );
            })}
          </dl>

          {isExtraField && <ExtraFieldIndicator className="ml-auto" />}
        </>
      }
    />
  );
}
