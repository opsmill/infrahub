import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";

import type { SchemaChangeImpact } from "@/entities/schema-changes/domain/model/schema-change";

export function getCalculationWarning(
  result: Pick<SchemaChangeImpact, "status" | "out_of_date" | "data_changed"> | null
) {
  if (result?.status !== SchemaChangeImpactStatus.DONE) return null;
  if (result.out_of_date) return "OUT_OF_DATE";
  if (result.data_changed === null) return "UNKNOWN";
  return result.data_changed ? "DATA_CHANGED" : null;
}

export function isImpactPending(status: SchemaChangeImpactStatus | undefined) {
  return status === SchemaChangeImpactStatus.WAITING || status === SchemaChangeImpactStatus.RUNNING;
}
