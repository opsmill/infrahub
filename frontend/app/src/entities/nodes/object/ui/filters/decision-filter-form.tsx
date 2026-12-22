import { Select, SelectItem, SelectList, SelectTrigger } from "@infrahub/ui";
import { useState } from "react";

import { FormField } from "@/shared/components/ui/form";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { isFieldFiltered } from "@/entities/nodes/filters/domain/rules/is-field-filtered";
import { getCurrentFilterCondition } from "@/entities/nodes/filters/ui/get-current-filter-condition";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import {
  EXACT_MATCH_FILTER_CONDITION_OPTIONS,
  FILTER_CONDITION,
  type FilterCondition,
  FilterConditionSelect,
} from "@/entities/nodes/object/ui/filters/filter-condition-select";
import { FilterFormLayout } from "@/entities/nodes/object/ui/filters/filter-form-layout";
import type { DecisionOption } from "@/entities/role-manager/domain/use-cases/get-decision-options";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";

export interface DecisionFilterFormProps {
  attributeSchema: AttributeSchema;
  options: DecisionOption[];
  onSuccess?: () => void;
}

export function DecisionFilterForm({
  attributeSchema,
  options,
  onSuccess,
}: DecisionFilterFormProps) {
  const [filters, setFilters] = useFilters();
  const currentFilter = filters.find((f) => isFieldFiltered(f, attributeSchema.name));
  const [condition, setCondition] = useState<FilterCondition>(
    getCurrentFilterCondition(currentFilter) ?? FILTER_CONDITION.CONTAINS
  );

  const handleSubmit = (formData: Record<string, unknown>) => {
    const cleanedFilters = filters.filter((f) => !isFieldFiltered(f, attributeSchema.name));

    if (condition === FILTER_CONDITION.CONTAINS) {
      const raw = formData.decision;
      if (raw === undefined || raw === null || raw === "") {
        setFilters(cleanedFilters);
        return;
      }
      const numericValue = typeof raw === "number" ? raw : Number(raw);
      const newFilter: Filter = {
        name: `${attributeSchema.name}__value`,
        value: numericValue,
      };
      setFilters([...cleanedFilters, newFilter]);
      return;
    }

    if (condition === FILTER_CONDITION.IS_EMPTY) {
      setFilters([...cleanedFilters, { name: `${attributeSchema.name}__isnull`, value: true }]);
      return;
    }

    if (condition === FILTER_CONDITION.IS_NOT_EMPTY) {
      setFilters([...cleanedFilters, { name: `${attributeSchema.name}__isnull`, value: false }]);
      return;
    }
  };

  const defaultValue =
    currentFilter && getCurrentFilterCondition(currentFilter) === FILTER_CONDITION.CONTAINS
      ? Number(currentFilter.value)
      : undefined;

  return (
    <FilterFormLayout
      label={attributeSchema.label}
      condition={
        <FilterConditionSelect
          options={EXACT_MATCH_FILTER_CONDITION_OPTIONS}
          value={condition}
          onChange={setCondition}
        />
      }
      testId="decision-filter-form"
      onSubmit={(formData) => {
        handleSubmit(formData);
        onSuccess?.();
      }}
    >
      {condition === FILTER_CONDITION.CONTAINS && (
        <FormField
          name="decision"
          defaultValue={defaultValue}
          render={({ field }) => (
            <Select
              aria-label="select a decision"
              placeholder="Select a decision"
              value={field.value ?? null}
              onChange={(key) => field.onChange(key)}
            >
              <SelectTrigger className="min-w-40" />

              <SelectList items={options}>
                {(item) => <SelectItem id={item.value}>{item.label}</SelectItem>}
              </SelectList>
            </Select>
          )}
        />
      )}
    </FilterFormLayout>
  );
}
