import { Badge } from "@/shared/components/ui/badge";

import { formatEnumValue, getStatusTone } from "@/entities/schema-changes/ui/schema-change.view";

export function SchemaChangeStatusBadge({ status }: { status: string }) {
  return <Badge variant={getStatusTone(status)}>{formatEnumValue(status)}</Badge>;
}
