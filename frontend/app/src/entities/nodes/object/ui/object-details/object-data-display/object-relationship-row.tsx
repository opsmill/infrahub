import type React from "react";
import * as R from "remeda";

import { Col } from "@/shared/components/container";
import { HOVER_REVEAL_AREA } from "@/shared/components/display/hover-reveal";
import { Link } from "@/shared/components/ui/link";

import type {
  NodeCore,
  NodeObjectWithMetadata,
  NodeRelationshipManyWithMetadata,
  NodeRelationshipOneWithMetadata,
  NodeRelationshipWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { isNodeRelationshipOne } from "@/entities/nodes/object/domain/rules/is-node-relationship-one";
import { FieldEditLock } from "@/entities/nodes/object/ui/metadata/field-edit-lock";
import { FieldMetadata } from "@/entities/nodes/object/ui/metadata/field-metadata";
import { ExtraFieldIndicator } from "@/entities/nodes/object/ui/object-details/object-data-display/extra-field-indicator";
import { ObjectDataRow } from "@/entities/nodes/object/ui/object-details/object-data-display/object-data-row";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";

interface ObjectRelationshipRowProps {
  objectData: NodeObjectWithMetadata;
  relationshipSchema: RelationshipSchema;
  relationshipData: NodeRelationshipWithMetadata;
  details?: React.ReactNode;
}

export function ObjectRelationshipRow({
  objectData,
  relationshipSchema,
  relationshipData,
  details,
}: ObjectRelationshipRowProps) {
  if (isNodeRelationshipOne(relationshipData)) {
    return (
      <RelationshipOneRow
        objectData={objectData}
        relationshipSchema={relationshipSchema}
        relationshipData={relationshipData}
        details={details}
      />
    );
  }

  return (
    <RelationshipManyRow
      objectData={objectData}
      relationshipSchema={relationshipSchema}
      relationshipData={relationshipData}
      details={details}
    />
  );
}

interface RelationshipOneRowProps {
  objectData: NodeObjectWithMetadata;
  relationshipSchema: RelationshipSchema;
  relationshipData: NodeRelationshipOneWithMetadata;
  details?: React.ReactNode;
}

function RelationshipOneRow({
  objectData,
  relationshipSchema,
  relationshipData,
  details,
}: RelationshipOneRowProps) {
  const relatedNode = relationshipData.node;
  const relationshipProperties = relationshipData.properties;

  return (
    <ObjectDataRow
      className={HOVER_REVEAL_AREA}
      fieldSchema={relationshipSchema}
      objectKind={objectData.__typename}
      details={details}
      value={
        <>
          {relatedNode ? (
            <Link to={getObjectDetailsUrl(relatedNode.__typename, relatedNode.id)}>
              {getNodeLabel(relatedNode)}
            </Link>
          ) : (
            "-"
          )}

          <FieldEditLock fieldSchema={relationshipSchema} fieldData={relationshipData} />

          {relationshipProperties && (
            <FieldMetadata
              objectData={objectData}
              fieldSchema={relationshipSchema}
              fieldData={relationshipData}
            />
          )}

          {relationshipSchema.display === "extra" && <ExtraFieldIndicator className="ml-auto" />}
        </>
      }
    />
  );
}

interface RelationshipManyRowProps {
  objectData: NodeObjectWithMetadata;
  relationshipSchema: RelationshipSchema;
  relationshipData: NodeRelationshipManyWithMetadata;
  details?: React.ReactNode;
}

function RelationshipManyRow({
  objectData,
  relationshipSchema,
  relationshipData,
  details,
}: RelationshipManyRowProps) {
  const relatedNodes = relationshipData.edges.map((edge) => edge.node).filter(R.isNonNullish);

  return (
    <ObjectDataRow
      className={HOVER_REVEAL_AREA}
      fieldSchema={relationshipSchema}
      objectKind={objectData.__typename}
      details={details}
      value={
        <>
          <RelatedNodeLinks nodes={relatedNodes} />

          <FieldEditLock fieldSchema={relationshipSchema} fieldData={relationshipData} />

          <FieldMetadata
            objectData={objectData}
            fieldSchema={relationshipSchema}
            fieldData={relationshipData}
          />

          {relationshipSchema.display === "extra" && <ExtraFieldIndicator className="ml-auto" />}
        </>
      }
    />
  );
}

function RelatedNodeLinks({ nodes }: { nodes: NodeCore[] }) {
  if (nodes.length === 0) return "-";

  return (
    <Col className="items-start gap-0">
      {nodes.map((node) => (
        <Link key={node.id} to={getObjectDetailsUrl(node.__typename, node.id)}>
          {getNodeLabel(node)}
        </Link>
      ))}
    </Col>
  );
}
