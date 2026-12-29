import { useState } from "react";

import type { BranchStatus } from "@/shared/api/graphql/generated/types";
import { FormField } from "@/shared/components/ui/form";

import { BRANCH_FIELD_SCHEMAS } from "@/entities/branches/ui/branches-table/branch-field-schemas";
import { BranchStatusEnum } from "@/entities/branches/ui/filters/branch-status-enum";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { getCurrentFilterCondition } from "@/entities/nodes/filters/ui/get-current-filter-condition";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import {
  ATTRIBUTE_FILTER_CONDITION_OPTIONS,
  FILTER_CONDITION,
  type FilterCondition,
  FilterConditionSelect,
} from "@/entities/nodes/object/ui/filters/filter-condition-select";
import { FilterFormLayout } from "@/entities/nodes/object/ui/filters/filter-form-layout";

export interface BranchStatusFilterFormProps {
  onSuccess?: () => void;
}

export function BranchStatusFilterForm({ onSuccess }: BranchStatusFilterFormProps) {
  const [filters, setFilters] = useFilters();
  const fieldSchema = BRANCH_FIELD_SCHEMAS.status;
  const currentFilter = filters.find((filter) => filter.name.startsWith(fieldSchema.name));
  const [condition, setCondition] = useState<FilterCondition>(
    getCurrentFilterCondition(currentFilter) ?? FILTER_CONDITION.CONTAINS
  );

  const handleSubmit = (formData: Record<string, BranchStatus | null>) => {
    if (condition === FILTER_CONDITION.CONTAINS) {
      const { attribute } = formData;

      if (!attribute) {
        return setFilters(filters.filter((f) => !f.name.startsWith(fieldSchema.name)));
      }

      const newFilter: Filter = {
        name: `${fieldSchema.name}__value`,
        value: attribute,
      };

      return setFilters([
        ...filters.filter((f) => !f.name.startsWith(fieldSchema.name)),
        newFilter,
      ]);
    }

    if (condition === FILTER_CONDITION.IS_EMPTY) {
      return setFilters([
        ...filters.filter((f) => !f.name.startsWith(fieldSchema.name)),
        {
          name: `${fieldSchema.name}__isnull`,
          value: true,
        },
      ]);
    }

    if (condition === FILTER_CONDITION.IS_NOT_EMPTY) {
      return setFilters([
        ...filters.filter((f) => !f.name.startsWith(fieldSchema.name)),
        {
          name: `${fieldSchema.name}__isnull`,
          value: false,
        },
      ]);
    }
  };

  return (
    <FilterFormLayout
      label={fieldSchema.label}
      condition={
        <FilterConditionSelect
          options={ATTRIBUTE_FILTER_CONDITION_OPTIONS}
          value={condition}
          onChange={setCondition}
        />
      }
      testId="decision-filter-form"
      onSubmit={(formData) => {
        handleSubmit(formData as Record<string, BranchStatus | null>);
        onSuccess?.();
      }}
      data-testid="branch-status-filter-form"
    >
      {condition === FILTER_CONDITION.CONTAINS && (
        <FormField
          name="attribute"
          defaultValue={
            currentFilter && getCurrentFilterCondition(currentFilter) === FILTER_CONDITION.CONTAINS
              ? currentFilter.value
              : undefined
          }
          render={({ field }) => (
            <BranchStatusEnum
              value={field.value as BranchStatus | null}
              onChange={field.onChange}
              defaultOpen
            />
          )}
        />
      )}
    </FilterFormLayout>
  );
}
