import type React from "react";

import { Row } from "@/shared/components/container";

import { RELATIONSHIP_COLUMN_SURFACE } from "@/entities/nodes/columns/domain/rules/column-surfaces";
import { ColumnsPicker } from "@/entities/nodes/columns/ui/columns-picker";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

export interface RelationshipTableToolbarProps {
  schema: ModelSchema;
  actions?: React.ReactNode;
}

/**
 * The relationship tab's own toolbar row: the column checklist on the left and the host's actions
 * on the right, matching the object list toolbar.
 *
 * The schema arrives as a prop rather than from `useObjectTableContext()` because two of
 * `RelationshipTable`'s three hosts (`ipam-details-relationship-page.tsx`,
 * `repository-objects-manager.tsx`) render it without an `ObjectTableProvider`, so reading the
 * context here would throw. The surface is named explicitly for the same reason.
 */
export function RelationshipTableToolbar({ schema, actions }: RelationshipTableToolbarProps) {
  return (
    <Row className="items-center p-2">
      <ColumnsPicker schema={schema} surface={RELATIONSHIP_COLUMN_SURFACE} />
      {actions && <Row className="ml-auto items-center">{actions}</Row>}
    </Row>
  );
}
