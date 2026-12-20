import { useState } from "react";

import type { FormAttributeValue } from "@/shared/components/form/type";
import { FormField } from "@/shared/components/ui/form";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { isFieldFiltered } from "@/entities/nodes/filters/domain/rules/is-field-filtered";
import { getCurrentFilterCondition } from "@/entities/nodes/filters/ui/get-current-filter-condition";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import { DynamicFilterInput } from "@/entities/nodes/object/ui/filters/dynamic-filter-input";
import {
  FILTER_CONDITION,
  type FilterCondition,
  FilterConditionSelect,
  getAvailableFilterConditions,
  type SupportedFilterConditions,
} from "@/entities/nodes/object/ui/filters/filter-condition-select";
import { FilterFormLayout } from "@/entities/nodes/object/ui/filters/filter-form-layout";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";

export type AttributeFilterFormProps = {
  attributeSchema: AttributeSchema;
  filterConditions?: SupportedFilterConditions;
  isExactMatch?: boolean;
  onSuccess?: () => void;
};

export function AttributeFilterForm({
  attributeSchema,
  filterConditions,
  isExactMatch,
  onSuccess,
}: AttributeFilterFormProps) {
  const [filters, setFilters] = useFilters();
  const currentFilter = filters.find((filter) => isFieldFiltered(filter, attributeSchema.name));
  const isDatetime = attributeSchema.kind === ATTRIBUTE_KIND.DATETIME;
  const filterType = isDatetime ? "datetime" : isExactMatch ? "exact-attribute" : "attribute";
  const availableConditions = getAvailableFilterConditions(filterType, filterConditions);
  const currentCondition = getCurrentFilterCondition(currentFilter);
  const preferredCondition =
    currentCondition ?? (isDatetime ? FILTER_CONDITION.IS_EMPTY : FILTER_CONDITION.CONTAINS);
  const isCurrentFilterShown =
    !currentFilter || availableConditions.some((option) => option.key === currentCondition);
  const [condition, setCondition] = useState<FilterCondition>(
    availableConditions.some((option) => option.key === preferredCondition)
      ? preferredCondition
      : (availableConditions[0]?.key ?? preferredCondition)
  );

  const handleSubmit = (formData: Record<string, FormAttributeValue["value"]>) => {
    if (condition === FILTER_CONDITION.CONTAINS) {
      const { attribute } = formData;

      if (!attribute && attribute !== 0 && attribute !== false) {
        // An empty input clears the filter it was showing, but a filter whose condition this form
        // cannot offer was never on screen to be cleared.
        if (!isCurrentFilterShown) return;

        return setFilters(filters.filter((f) => !isFieldFiltered(f, attributeSchema.name)));
      }

      const isAttributeArray = Array.isArray(attribute);
      const newFilter: Filter = {
        name: `${attributeSchema.name}__${isAttributeArray ? "values" : "value"}`,
        value: attribute,
      };

      if (currentFilter) {
        return setFilters(
          filters.map((f) => (isFieldFiltered(f, attributeSchema.name) ? newFilter : f))
        );
      } else {
        return setFilters([...filters, newFilter]);
      }
    }

    if (condition === FILTER_CONDITION.IS_EMPTY) {
      return setFilters([
        ...filters.filter((f) => f.name !== currentFilter?.name),
        {
          name: `${attributeSchema.name}__isnull`,
          value: true,
        },
      ]);
    }

    if (condition === FILTER_CONDITION.IS_NOT_EMPTY) {
      return setFilters([
        ...filters.filter((f) => f.name !== currentFilter?.name),
        {
          name: `${attributeSchema.name}__isnull`,
          value: false,
        },
      ]);
    }
  };

  return (
    <FilterFormLayout
      label={attributeSchema.label}
      condition={
        <FilterConditionSelect
          options={availableConditions}
          value={condition}
          onChange={setCondition}
        />
      }
      testId="attribute-filter-form"
      onSubmit={(formData) => {
        handleSubmit(formData as Record<string, FormAttributeValue["value"]>);
        onSuccess?.();
      }}
    >
      {condition === FILTER_CONDITION.CONTAINS && (
        <FormField
          name="attribute"
          defaultValue={
            currentFilter && currentCondition === condition ? currentFilter.value : undefined
          }
          render={({ field }) => {
            return <DynamicFilterInput {...field} fieldSchema={attributeSchema} />;
          }}
        />
      )}
    </FilterFormLayout>
  );
}
