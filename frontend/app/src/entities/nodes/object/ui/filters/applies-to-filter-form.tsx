import { Select, SelectItem, SelectList, SelectTrigger } from "@infrahub/ui";
import { useState } from "react";

import { FormField } from "@/shared/components/ui/form";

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
import { objectPermissionAppliesTo } from "@/entities/role-manager/domain/model/applies-to";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";

export interface AppliesToFilterFormProps {
  attributeSchema: AttributeSchema;
  onSuccess?: () => void;
}

export function AppliesToFilterForm({ attributeSchema, onSuccess }: AppliesToFilterFormProps) {
  const [filters, setFilters] = useFilters();
  const currentFilter = filters.find((f) => isFieldFiltered(f, attributeSchema.name));
  const [condition, setCondition] = useState<FilterCondition>(
    getCurrentFilterCondition(currentFilter) ?? FILTER_CONDITION.CONTAINS
  );

  const handleSubmit = ({ appliesTo }: Record<string, unknown>) => {
    const cleanedFilters = filters.filter((f) => !isFieldFiltered(f, attributeSchema.name));

    if (condition === FILTER_CONDITION.CONTAINS) {
      setFilters(
        appliesTo
          ? [...cleanedFilters, { name: `${attributeSchema.name}__value`, value: appliesTo }]
          : cleanedFilters
      );
      return;
    }

    setFilters([
      ...cleanedFilters,
      { name: `${attributeSchema.name}__isnull`, value: condition === FILTER_CONDITION.IS_EMPTY },
    ]);
  };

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
      testId="applies-to-filter-form"
      onSubmit={(formData) => {
        handleSubmit(formData);
        onSuccess?.();
      }}
    >
      {condition === FILTER_CONDITION.CONTAINS && (
        <FormField
          name="appliesTo"
          defaultValue={
            getCurrentFilterCondition(currentFilter) === FILTER_CONDITION.CONTAINS
              ? currentFilter?.value
              : undefined
          }
          render={({ field }) => (
            <Select
              aria-label="select nodes"
              placeholder="Select nodes"
              value={field.value ?? null}
              onChange={(key) => field.onChange(key)}
            >
              <SelectTrigger className="min-w-40" />

              <SelectList items={objectPermissionAppliesTo}>
                {(item) => <SelectItem id={item.value}>{item.label}</SelectItem>}
              </SelectList>
            </Select>
          )}
        />
      )}
    </FilterFormLayout>
  );
}
