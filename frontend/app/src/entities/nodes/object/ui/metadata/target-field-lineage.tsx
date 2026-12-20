import type { DataLineage } from "@/entities/nodes/object/domain/model/node-metadata";
import { givesOwnersOrSources } from "@/entities/nodes/object/domain/rules/gives-owners-or-sources";
import { GivenLineageDisclosure } from "@/entities/nodes/object/ui/metadata/given-lineage-disclosure";
import { toGivenLineage } from "@/entities/nodes/object/ui/metadata/given-value";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { useFieldLabel } from "@/entities/schema/ui/hooks/use-field-label";

interface TargetFieldLineageProps {
  fieldSchema: AttributeSchema | RelationshipSchema;
  lineage: DataLineage | undefined;
}

/** The owners and the sources that a profile or an object template gives to one field of its nodes. */
export function TargetFieldLineage({ fieldSchema, lineage }: TargetFieldLineageProps) {
  const fieldLabel = useFieldLabel(fieldSchema);

  if (!lineage || !givesOwnersOrSources(lineage)) return null;

  const givenLineage = toGivenLineage(lineage);
  if (!givenLineage) return null;

  return (
    <div className="pb-1">
      <GivenLineageDisclosure
        label={<span className="sr-only">{fieldLabel}, given to target objects:</span>}
        lineage={givenLineage}
        inheritedOwnersText="Inherited: same as target object"
      />
    </div>
  );
}
