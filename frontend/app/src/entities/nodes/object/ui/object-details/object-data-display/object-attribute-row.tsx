import type React from "react";

import { HOVER_REVEAL_AREA } from "@/shared/components/display/hover-reveal";

import { ObjectAttributeValue } from "@/entities/nodes/getObjectItemDisplayValue";
import type {
  NodeAttributeWithMetadata,
  NodeObjectWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { FieldEditLock } from "@/entities/nodes/object/ui/metadata/field-edit-lock";
import { FieldMetadata } from "@/entities/nodes/object/ui/metadata/field-metadata";
import { ExtraFieldIndicator } from "@/entities/nodes/object/ui/object-details/object-data-display/extra-field-indicator";
import { ObjectDataRow } from "@/entities/nodes/object/ui/object-details/object-data-display/object-data-row";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";

interface ObjectAttributeRowProps {
  objectData: NodeObjectWithMetadata;
  attributeSchema: AttributeSchema;
  attributeData: NodeAttributeWithMetadata;
  details?: React.ReactNode;
}

export function ObjectAttributeRow({
  objectData,
  attributeSchema,
  attributeData,
  details,
}: ObjectAttributeRowProps) {
  return (
    <ObjectDataRow
      className={HOVER_REVEAL_AREA}
      fieldSchema={attributeSchema}
      objectKind={objectData.__typename}
      details={details}
      value={
        <>
          <ObjectAttributeValue attributeSchema={attributeSchema} attributeData={attributeData} />

          <FieldEditLock fieldSchema={attributeSchema} fieldData={attributeData} />

          <FieldMetadata
            objectData={objectData}
            fieldSchema={attributeSchema}
            fieldData={attributeData}
          />

          {attributeSchema.display === "extra" && <ExtraFieldIndicator className="ml-auto" />}
        </>
      }
    />
  );
}
