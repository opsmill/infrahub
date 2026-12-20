import { useState } from "react";

import type { FormAttributeValue } from "@/shared/components/form/type";
import { FormField } from "@/shared/components/ui/form";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { getFieldLineageFilterName } from "@/entities/nodes/filters/domain/rules/filter-name";
import { isFieldValueFilter } from "@/entities/nodes/filters/domain/rules/is-field-filtered";
import { parseFilterNode } from "@/entities/nodes/filters/domain/rules/parse-filter-node";
import { upsertFilter } from "@/entities/nodes/filters/domain/rules/upsert-filter";
import { getCurrentFilterCondition } from "@/entities/nodes/filters/ui/get-current-filter-condition";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import { DynamicFilterInput } from "@/entities/nodes/object/ui/filters/dynamic-filter-input";
import {
  FILTER_CONDITION,
  type FilterCondition,
  FilterConditionSelect,
  getAvailableFilterConditions,
  getConditionLineageKey,
  type SupportedFilterConditions,
} from "@/entities/nodes/object/ui/filters/filter-condition-select";
import { FilterFormLayout } from "@/entities/nodes/object/ui/filters/filter-form-layout";
import { LineageFilterField } from "@/entities/nodes/object/ui/filters/lineage-filter-field";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";

export type AttributeFilterFormProps = {
  attributeSchema: AttributeSchema;
  filterConditions?: SupportedFilterConditions;
  isExactMatch?: boolean;
  /** Offers the conditions on the owner and on the source of the attribute. */
  hasLineageFilters?: boolean;
  /** The condition the form opens on, for a caller that edits one filter of the attribute. */
  initialCondition?: FilterCondition;
  onSuccess?: () => void;
};

export function AttributeFilterForm({
  attributeSchema,
  filterConditions,
  isExactMatch,
  hasLineageFilters,
  initialCondition,
  onSuccess,
}: AttributeFilterFormProps) {
  const [filters, setFilters] = useFilters();
  const fieldName = attributeSchema.name;
  const currentFilter = filters.find((filter) => isFieldValueFilter(filter, fieldName));
  const isDatetime = attributeSchema.kind === ATTRIBUTE_KIND.DATETIME;
  const filterType = isDatetime ? "datetime" : isExactMatch ? "exact-attribute" : "attribute";
  const lineageConditions = hasLineageFilters
    ? getAvailableFilterConditions("field-lineage", filterConditions)
    : [];
  const availableConditions = [
    ...getAvailableFilterConditions(filterType, filterConditions),
    ...lineageConditions,
  ];
  const currentCondition = getCurrentFilterCondition(currentFilter);
  const currentLineageCondition = lineageConditions.find(({ key }) => {
    const lineageKey = getConditionLineageKey(key);
    return (
      lineageKey !== null &&
      filters.some((filter) => filter.name === getFieldLineageFilterName(fieldName, lineageKey))
    );
  })?.key;
  const isCurrentFilterShown =
    !currentFilter || availableConditions.some((option) => option.key === currentCondition);
  const [condition, setCondition] = useState<FilterCondition>(() => {
    const defaultCondition = isDatetime ? FILTER_CONDITION.IS_EMPTY : FILTER_CONDITION.CONTAINS;
    const preferredConditions = [
      initialCondition,
      currentLineageCondition,
      currentCondition,
      defaultCondition,
    ];

    return (
      preferredConditions.find((preferredCondition) =>
        availableConditions.some((option) => option.key === preferredCondition)
      ) ??
      availableConditions[0]?.key ??
      defaultCondition
    );
  });
  const lineageKey = getConditionLineageKey(condition);

  const handleSubmit = (formData: Record<string, unknown>) => {
    if (lineageKey) {
      const lineageFilterName = getFieldLineageFilterName(fieldName, lineageKey);
      const node = parseFilterNode(formData[lineageKey]);

      if (!node) {
        return setFilters(filters.filter((filter) => filter.name !== lineageFilterName));
      }

      return setFilters(
        upsertFilter(
          filters,
          { name: lineageFilterName, value: node },
          (filter) => filter.name === lineageFilterName
        )
      );
    }

    if (condition === FILTER_CONDITION.CONTAINS) {
      const attribute = formData.attribute as FormAttributeValue["value"];

      if (!attribute && attribute !== 0 && attribute !== false) {
        // An empty input clears the filter it was showing, but a filter whose condition this form
        // cannot offer was never on screen to be cleared.
        if (!isCurrentFilterShown) return;

        return setFilters(filters.filter((filter) => !isFieldValueFilter(filter, fieldName)));
      }

      const newFilter: Filter = {
        name: `${fieldName}__${Array.isArray(attribute) ? "values" : "value"}`,
        value: attribute,
      };

      return setFilters(
        upsertFilter(filters, newFilter, (filter) => isFieldValueFilter(filter, fieldName))
      );
    }

    if (condition === FILTER_CONDITION.IS_EMPTY) {
      return setFilters([
        ...filters.filter((f) => f.name !== currentFilter?.name),
        {
          name: `${fieldName}__isnull`,
          value: true,
        },
      ]);
    }

    if (condition === FILTER_CONDITION.IS_NOT_EMPTY) {
      return setFilters([
        ...filters.filter((f) => f.name !== currentFilter?.name),
        {
          name: `${fieldName}__isnull`,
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
        handleSubmit(formData);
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

      {lineageKey && (
        <LineageFilterField
          key={lineageKey}
          // A field for each condition, so the list of one never opens on the node of the other.
          name={lineageKey}
          lineageKey={lineageKey}
          defaultValue={parseFilterNode(
            filters.find(
              (filter) => filter.name === getFieldLineageFilterName(fieldName, lineageKey)
            )?.value
          )}
        />
      )}
    </FilterFormLayout>
  );
}
