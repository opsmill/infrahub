import { Button } from "@infrahub/ui";

import { Row } from "@/shared/components/container";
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
      render={({ field }) => {
        const selected = parseFilterNode(field.value);
        return (
          <>
            <LineageMetadataFilterList
              lineageMetadataKey={lineageMetadataKey}
              selectedId={selected?.id ?? null}
              onSelect={field.onChange}
            />
            {selected && (
              <Row className="w-80 shrink-0 items-center justify-between">
                <span className="truncate text-sm">{selected.display_label}</span>
                <Button
                  size="xs"
                  variant="ghost"
                  aria-label={`Clear ${lineageMetadataKey}`}
                  onPress={() => field.onChange(null)}
                >
                  Clear
                </Button>
              </Row>
            )}
          </>
        );
      }}
    />
  );
}
