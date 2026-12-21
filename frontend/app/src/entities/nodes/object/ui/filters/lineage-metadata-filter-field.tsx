import { FormField } from "@/shared/components/ui/form";

import type { FilterNode } from "@/entities/nodes/filters/domain/model/filter";
import type { LineageMetadataFilterKey } from "@/entities/nodes/filters/domain/model/lineage-metadata-filter";
import { parseFilterNode } from "@/entities/nodes/filters/domain/rules/parse-filter-node";
import { LineageMetadataFilterList } from "@/entities/nodes/object/ui/filters/lineage-metadata-filter-list";

interface LineageMetadataFilterFieldProps {
  name: string;
  lineageMetadataKey: LineageMetadataFilterKey;
  defaultValue: FilterNode | null;
}

export function LineageMetadataFilterField({
  name,
  lineageMetadataKey,
  defaultValue,
}: LineageMetadataFilterFieldProps) {
  return (
    <FormField
      name={name}
      defaultValue={defaultValue ?? undefined}
      render={({ field }) => (
        <LineageMetadataFilterList
          lineageMetadataKey={lineageMetadataKey}
          selectedId={parseFilterNode(field.value)?.id ?? null}
          onSelect={field.onChange}
        />
      )}
    />
  );
}
