import { type ColumnDef, createColumnHelper } from "@tanstack/react-table";

import { TableCell } from "@/shared/components/table/table-cell";

import type { NodeAttribute, NodeObject } from "@/entities/nodes/object/domain/model/node";
import { TableColumnHeader } from "@/entities/nodes/object/ui/object-table/cells/table-column-header";
import type { DecisionOption } from "@/entities/role-manager/domain/use-cases/get-decision-options";
import type { AttributeSchema, ModelSchema } from "@/entities/schema/domain/model/schema";

const columnHelper = createColumnHelper<NodeObject>();

interface GetDecisionColumnParams {
  schema: ModelSchema;
  attributeSchema: AttributeSchema;
  options: DecisionOption[];
}

export function getDecisionColumn({
  schema,
  attributeSchema,
  options,
}: GetDecisionColumnParams): ColumnDef<NodeObject> {
  return columnHelper.accessor("decision", {
    header: () => (
      <TableColumnHeader
        schema={schema}
        columnSchema={attributeSchema}
        filterDefinition={{ type: "permission-decision", schema: attributeSchema, options }}
      />
    ),
    cell: ({ cell }) => {
      const attributeData = cell.getValue() as NodeAttribute | undefined;
      const value = attributeData?.value;
      const option = options.find((o) => o.value === value);
      return <TableCell>{option?.label}</TableCell>;
    },
  }) as ColumnDef<NodeObject>;
}
