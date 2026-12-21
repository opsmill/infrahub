import { isFieldFiltered } from "@/entities/nodes/filters/domain/rules/is-field-filtered";
import { parseFilterNode } from "@/entities/nodes/filters/domain/rules/parse-filter-node";
import { upsertFilter } from "@/entities/nodes/filters/domain/rules/upsert-filter";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import type { LineageMetadataFilterDefinition } from "@/entities/nodes/object/domain/model/filter-definition";
import { FilterFormLayout } from "@/entities/nodes/object/ui/filters/filter-form-layout";
import { LineageMetadataFilterField } from "@/entities/nodes/object/ui/filters/lineage-metadata-filter-field";

const LINEAGE_FIELD_NAME = "lineage";

export interface LineageMetadataFilterFormProps {
  definition: LineageMetadataFilterDefinition;
  onSuccess?: () => void;
}

export function LineageMetadataFilterForm({
  definition,
  onSuccess,
}: LineageMetadataFilterFormProps) {
  const [filters, setFilters] = useFilters();
  const filterName = `${definition.name}__ids`;
  const currentValue: unknown = filters.find((filter) => filter.name === filterName)?.value;
  const currentNode = Array.isArray(currentValue) ? parseFilterNode(currentValue[0]) : null;

  const handleSubmit = (formData: Record<string, unknown>) => {
    const node = parseFilterNode(formData[LINEAGE_FIELD_NAME]);

    if (!node) {
      return setFilters(filters.filter((filter) => filter.name !== filterName));
    }

    return setFilters(
      upsertFilter(filters, { name: filterName, value: [node] }, (filter) =>
        isFieldFiltered(filter, definition.name)
      )
    );
  };

  return (
    <FilterFormLayout
      label={definition.label}
      condition={<span className="px-1 text-sm">is</span>}
      testId="metadata-lineage-filter-form"
      onSubmit={(formData) => {
        handleSubmit(formData);
        onSuccess?.();
      }}
    >
      <LineageMetadataFilterField
        name={LINEAGE_FIELD_NAME}
        lineageMetadataKey={definition.lineageMetadataKey}
        defaultValue={currentNode}
      />
    </FilterFormLayout>
  );
}
