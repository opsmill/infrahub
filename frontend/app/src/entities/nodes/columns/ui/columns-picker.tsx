import { Button, Popover, PopoverTrigger } from "@infrahub/ui";
import { Columns3Icon } from "lucide-react";

import { CountBadge } from "@/shared/components/display/count-badge";

import type { ColumnSurface } from "@/entities/nodes/columns/domain/model/column-surface";
import { ColumnsEditor } from "@/entities/nodes/columns/ui/columns-editor";
import { useColumnVisibility } from "@/entities/nodes/columns/ui/hooks/use-column-visibility";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

interface ColumnsPickerProps {
  schema: ModelSchema;
  surface?: ColumnSurface;
}

/**
 * The toolbar entry point to the column checklist.
 *
 * The badge counts the departures from the surface's default column set rather than the hidden
 * columns: revealing a column customizes the view just as much as hiding one.
 *
 * Only departures naming a column this surface offers are counted, so a param naming a field the
 * schema does not have shows nothing here.
 */
export function ColumnsPicker({ schema, surface }: ColumnsPickerProps) {
  const { customizedColumnCount } = useColumnVisibility(schema, surface);

  return (
    <ColumnsPickerTrigger customizedColumnCount={customizedColumnCount}>
      <ColumnsEditor schema={schema} surface={surface} />
    </ColumnsPickerTrigger>
  );
}

interface ColumnsPickerTriggerProps {
  customizedColumnCount: number;
  /** The checklist the popover shows. */
  children: React.ReactNode;
}

export function ColumnsPickerTrigger({
  customizedColumnCount,
  children,
}: ColumnsPickerTriggerProps) {
  return (
    <PopoverTrigger>
      <Button variant="input" size="sm">
        <Columns3Icon /> Columns
        {customizedColumnCount > 0 && <CountBadge count={customizedColumnCount} />}
      </Button>

      <Popover placement="bottom start">{children}</Popover>
    </PopoverTrigger>
  );
}
