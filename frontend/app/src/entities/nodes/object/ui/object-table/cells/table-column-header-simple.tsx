import { cellHeaderStyle, cellsStyle } from "@/shared/components/table/style";
import { classNames } from "@/shared/utils/common";

import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { FieldSchemaIcon } from "@/entities/schema/ui/field-schema-icon";
import { useFieldLabel } from "@/entities/schema/ui/hooks/use-field-label";

export interface TableColumnHeaderSimpleProps {
  columnSchema: AttributeSchema | RelationshipSchema;
  className?: string;
  role?: React.AriaRole;
}

export function TableColumnHeaderSimple({
  columnSchema,
  className,
  role,
}: TableColumnHeaderSimpleProps) {
  const label = useFieldLabel(columnSchema);

  return (
    <div role={role} className={classNames(cellsStyle, cellHeaderStyle, className)}>
      <FieldSchemaIcon fieldSchema={columnSchema} />
      <span className="mr-2 truncate">{label}</span>
    </div>
  );
}
