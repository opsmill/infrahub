import { useState } from "react";

import { FormField } from "@/shared/components/ui/form";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { isFieldFiltered } from "@/entities/nodes/filters/domain/rules/is-field-filtered";
import { getCurrentFilterCondition } from "@/entities/nodes/filters/ui/get-current-filter-condition";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import {
  FILTER_CONDITION,
  type FilterCondition,
  FilterConditionSelect,
  getAvailableFilterConditions,
  type SupportedFilterConditions,
} from "@/entities/nodes/object/ui/filters/filter-condition-select";
import { FilterFormLayout } from "@/entities/nodes/object/ui/filters/filter-form-layout";
import { RelationshipFilterCombobox } from "@/entities/nodes/object/ui/filters/relationship-filter-combobox";
import type { RelationshipNode } from "@/entities/nodes/relationships/domain/model/relationships";
import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export interface RelationshipFilterFormProps {
  relationshipSchema: RelationshipSchema;
  filterConditions?: SupportedFilterConditions;
  onSuccess?: () => void;
}

type FormData = {
  relationships: RelationshipNode[];
};

export function RelationshipFilterForm({
  relationshipSchema,
  filterConditions,
  onSuccess,
}: RelationshipFilterFormProps) {
  const [filters, setFilters] = useFilters();
  const { schema: peerSchema } = useSchema(relationshipSchema.peer);
  const currentFilter = filters.find((filter) => isFieldFiltered(filter, relationshipSchema.name));
  const [condition, setCondition] = useState<FilterCondition>(
    getCurrentFilterCondition(currentFilter) ?? FILTER_CONDITION.IS_ANY_OF
  );

  const handleSubmit = (data: FormData) => {
    if (condition === FILTER_CONDITION.IS_EMPTY) {
      return setFilters([
        ...filters.filter((f) => f.name !== currentFilter?.name),
        {
          name: `${relationshipSchema.name}__isnull`,
          value: true,
        },
      ]);
    }

    if (condition === FILTER_CONDITION.IS_NOT_EMPTY) {
      return setFilters([
        ...filters.filter((f) => f.name !== currentFilter?.name),
        {
          name: `${relationshipSchema.name}__isnull`,
          value: false,
        },
      ]);
    }

    if (condition === FILTER_CONDITION.IS_ANY_OF) {
      const { relationships } = data;

      if (!relationships?.length) {
        return setFilters(filters.filter((f) => !isFieldFiltered(f, relationshipSchema.name)));
      }

      const newFilter: Filter = {
        name: `${relationshipSchema.name}__ids`,
        value: relationships,
      };

      if (currentFilter) {
        return setFilters(
          filters.map((f) => (isFieldFiltered(f, relationshipSchema.name) ? newFilter : f))
        );
      } else {
        return setFilters([...filters, newFilter]);
      }
    }
  };

  return (
    <FilterFormLayout
      label={getRelationshipLabel(relationshipSchema, peerSchema)}
      condition={
        <FilterConditionSelect
          options={getAvailableFilterConditions("relationship", filterConditions)}
          value={condition}
          onChange={setCondition}
        />
      }
      testId="relationship-filter-form"
      onSubmit={(formData) => {
        handleSubmit(formData as FormData);
        onSuccess?.();
      }}
    >
      {condition === FILTER_CONDITION.IS_ANY_OF && (
        <FormField
          name="relationships"
          defaultValue={
            currentFilter && getCurrentFilterCondition(currentFilter) === FILTER_CONDITION.IS_ANY_OF
              ? currentFilter.value
              : undefined
          }
          render={({ field }) => (
            <RelationshipFilterCombobox
              peer={relationshipSchema.peer}
              value={field.value as RelationshipNode[] | undefined}
              onChange={field.onChange}
            />
          )}
        />
      )}
    </FilterFormLayout>
  );
}
