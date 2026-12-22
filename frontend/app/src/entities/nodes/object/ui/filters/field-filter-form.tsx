import { warnUnexpectedType } from "@/shared/utils/common";

import type { FilterDefinition } from "@/entities/nodes/object/domain/model/filter-definition";
import { AppliesToFilterForm } from "@/entities/nodes/object/ui/filters/applies-to-filter-form";
import { AttributeFilterForm } from "@/entities/nodes/object/ui/filters/attribute-filter-form";
import { DateMetadataFilterForm } from "@/entities/nodes/object/ui/filters/date-metadata-filter-form";
import { DecisionFilterForm } from "@/entities/nodes/object/ui/filters/decision-filter-form";
import type { FilterConditionSelectProps } from "@/entities/nodes/object/ui/filters/filter-condition-select";
import { RelationshipFilterForm } from "@/entities/nodes/object/ui/filters/relationship-filter-form";
import { UserMetadataFilterForm } from "@/entities/nodes/object/ui/filters/user-metadata-filter-form";

interface FieldFilterFormProps {
  definition: FilterDefinition;
  filterConditions?: FilterConditionSelectProps["filterConditions"];
  onSuccess: () => void;
}

export function FieldFilterForm({ definition, filterConditions, onSuccess }: FieldFilterFormProps) {
  switch (definition.type) {
    case "attribute":
      return (
        <AttributeFilterForm
          attributeSchema={definition.schema}
          filterConditions={filterConditions}
          isExactMatch={definition.isExactMatch}
          onSuccess={onSuccess}
        />
      );
    case "permission-decision":
      return (
        <DecisionFilterForm
          attributeSchema={definition.schema}
          options={definition.options}
          onSuccess={onSuccess}
        />
      );
    case "permission-applies-to":
      return <AppliesToFilterForm attributeSchema={definition.schema} onSuccess={onSuccess} />;
    case "relationship":
      return (
        <RelationshipFilterForm
          relationshipSchema={definition.schema}
          filterConditions={filterConditions}
          onSuccess={onSuccess}
        />
      );
    case "metadata-date":
      return <DateMetadataFilterForm definition={definition} onSuccess={onSuccess} />;
    case "metadata-user":
      return <UserMetadataFilterForm definition={definition} onSuccess={onSuccess} />;
    default:
      warnUnexpectedType(definition);
      return null;
  }
}
