import { FormField } from "@/shared/components/ui/form";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { isFieldFiltered } from "@/entities/nodes/filters/domain/rules/is-field-filtered";
import { upsertFilter } from "@/entities/nodes/filters/domain/rules/upsert-filter";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import type { MetadataUserFilterDefinition } from "@/entities/nodes/object/domain/model/filter-definition";
import {
  FILTER_CONDITION,
  FilterConditionSelect,
  METADATA_USER_FILTER_CONDITION_OPTIONS,
} from "@/entities/nodes/object/ui/filters/filter-condition-select";
import { FilterFormLayout } from "@/entities/nodes/object/ui/filters/filter-form-layout";
import { RelationshipFilterCombobox } from "@/entities/nodes/object/ui/filters/relationship-filter-combobox";
import type { RelationshipNode } from "@/entities/nodes/relationships/domain/model/relationships";

export interface UserMetadataFilterFormProps {
  definition: MetadataUserFilterDefinition;
  onSuccess?: () => void;
}

type UserFormData = {
  relationships: RelationshipNode[];
};

export function UserMetadataFilterForm({ definition, onSuccess }: UserMetadataFilterFormProps) {
  const [filters, setFilters] = useFilters();
  const currentFilter = filters.find((filter) => isFieldFiltered(filter, definition.name));

  const handleSubmit = (data: UserFormData) => {
    const { relationships } = data;

    if (!relationships?.length) {
      return setFilters(filters.filter((f) => !isFieldFiltered(f, definition.name)));
    }

    const newFilter: Filter = {
      name: `${definition.name}__ids`,
      value: relationships,
    };

    return setFilters(upsertFilter(filters, newFilter, (f) => isFieldFiltered(f, definition.name)));
  };

  return (
    <FilterFormLayout
      label={definition.label}
      condition={
        <FilterConditionSelect
          options={METADATA_USER_FILTER_CONDITION_OPTIONS}
          value={FILTER_CONDITION.IS_ANY_OF}
          onChange={() => {}}
        />
      }
      testId="metadata-user-filter-form"
      onSubmit={(formData) => {
        handleSubmit(formData as UserFormData);
        onSuccess?.();
      }}
    >
      <FormField
        name="relationships"
        defaultValue={currentFilter?.value ?? undefined}
        render={({ field }) => (
          <RelationshipFilterCombobox
            peer={definition.peer}
            value={field.value as RelationshipNode[] | undefined}
            onChange={field.onChange}
          />
        )}
      />
    </FilterFormLayout>
  );
}
