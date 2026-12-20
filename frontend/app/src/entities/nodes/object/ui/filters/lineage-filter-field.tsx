import { FormField } from "@/shared/components/ui/form";

import type { FilterNode } from "@/entities/nodes/filters/domain/model/filter";
import type { LineageFilterKey } from "@/entities/nodes/filters/domain/model/lineage-filter";
import { parseFilterNode } from "@/entities/nodes/filters/domain/rules/parse-filter-node";
import { LineageFilterList } from "@/entities/nodes/object/ui/filters/lineage-filter-list";

interface LineageFilterFieldProps {
  name: string;
  lineageKey: LineageFilterKey;
  defaultValue: FilterNode | null;
}

export function LineageFilterField({ name, lineageKey, defaultValue }: LineageFilterFieldProps) {
  return (
    <FormField
      name={name}
      defaultValue={defaultValue ?? undefined}
      render={({ field }) => (
        <LineageFilterList
          lineageKey={lineageKey}
          selectedId={parseFilterNode(field.value)?.id ?? null}
          onSelect={field.onChange}
        />
      )}
    />
  );
}
