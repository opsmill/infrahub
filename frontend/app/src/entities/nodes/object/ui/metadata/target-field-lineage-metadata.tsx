import type { LineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";
import { TargetLineageMetadataDisclosure } from "@/entities/nodes/object/ui/metadata/target-lineage-metadata-disclosure";
import { toTargetLineageMetadataSummary } from "@/entities/nodes/object/ui/metadata/target-lineage-metadata-summary";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { useFieldLabel } from "@/entities/schema/ui/hooks/use-field-label";

interface TargetFieldLineageMetadataProps {
  fieldSchema: AttributeSchema | RelationshipSchema;
  lineage: LineageMetadata | undefined;
}

/** The owners and the sources that a profile or an object template gives to one field of its nodes. */
export function TargetFieldLineageMetadata({
  fieldSchema,
  lineage,
}: TargetFieldLineageMetadataProps) {
  const fieldLabel = useFieldLabel(fieldSchema);

  if (!lineage) return null;

  const targetLineageMetadataSummary = toTargetLineageMetadataSummary(lineage);
  if (!targetLineageMetadataSummary) return null;

  return (
    <div className="pb-1">
      <TargetLineageMetadataDisclosure
        label={<span className="sr-only">{fieldLabel}, given to target objects:</span>}
        lineage={targetLineageMetadataSummary}
        inheritedOwnersText="Inherited: same as target object"
      />
    </div>
  );
}
