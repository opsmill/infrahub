import { HOVER_REVEAL_AREA } from "@/shared/components/display/hover-reveal";

import { ObjectAttributeValue } from "@/entities/nodes/getObjectItemDisplayValue";
import type {
  NodeAttributeWithMetadata,
  NodeObjectWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { AttributeMetadataList } from "@/entities/nodes/object/ui/metadata/attribute-metadata-list";
import { FieldEditLock } from "@/entities/nodes/object/ui/metadata/field-edit-lock";
import { FieldMetadata } from "@/entities/nodes/object/ui/metadata/field-metadata";
import { ExtraFieldIndicator } from "@/entities/nodes/object/ui/object-details/object-data-display/extra-field-indicator";
import { ObjectDataRow } from "@/entities/nodes/object/ui/object-details/object-data-display/object-data-row";
import type { Permission } from "@/entities/permission/domain/model/permission";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";

interface ObjectAttributeRowProps {
  objectData: NodeObjectWithMetadata;
  attributeSchema: AttributeSchema;
  attributeData: NodeAttributeWithMetadata;
  permission: Permission;
}

export function ObjectAttributeRow({
  objectData,
  attributeSchema,
  attributeData,
  permission,
}: ObjectAttributeRowProps) {
  return (
    <ObjectDataRow
      className={HOVER_REVEAL_AREA}
      fieldSchema={attributeSchema}
      objectKind={objectData.__typename}
      value={
        <>
          <ObjectAttributeValue attributeSchema={attributeSchema} attributeData={attributeData} />

          <FieldEditLock fieldSchema={attributeSchema} fieldData={attributeData} />

          <FieldMetadata
            objectData={objectData}
            fieldSchema={attributeSchema}
            metadata={attributeData}
            permission={permission}
          >
            <AttributeMetadataList attribute={attributeData} />
          </FieldMetadata>

          {attributeSchema.display === "extra" && <ExtraFieldIndicator className="ml-auto" />}
        </>
      }
    />
  );
}
