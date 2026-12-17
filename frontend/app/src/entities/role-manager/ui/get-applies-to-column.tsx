import { type ColumnDef, createColumnHelper } from "@tanstack/react-table";

import { TableCell } from "@/shared/components/table/table-cell";

import type { NodeAttribute, NodeObject } from "@/entities/nodes/object/domain/model/node";
import { TableColumnHeader } from "@/entities/nodes/object/ui/object-table/cells/table-column-header";
import {
  APPLIES_TO_ATTRIBUTE,
  objectPermissionAppliesTo,
} from "@/entities/role-manager/domain/model/applies-to";
import type { AttributeSchema, ModelSchema } from "@/entities/schema/domain/model/schema";

const columnHelper = createColumnHelper<NodeObject>();

interface GetAppliesToColumnParams {
  schema: ModelSchema;
  attributeSchema: AttributeSchema;
}

export function getAppliesToColumn({
  schema,
  attributeSchema,
}: GetAppliesToColumnParams): ColumnDef<NodeObject> {
  return columnHelper.accessor(APPLIES_TO_ATTRIBUTE, {
    header: () => (
      <TableColumnHeader
        schema={schema}
        columnSchema={attributeSchema}
        filterDefinition={{ type: "permission-applies-to", schema: attributeSchema }}
      />
    ),
    cell: ({ cell }) => {
      const attributeData = cell.getValue() as NodeAttribute | undefined;
      const option = objectPermissionAppliesTo.find(({ value }) => value === attributeData?.value);
      return <TableCell>{option?.label}</TableCell>;
    },
  }) as ColumnDef<NodeObject>;
}
