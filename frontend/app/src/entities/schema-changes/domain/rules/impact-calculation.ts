import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";

export function isImpactPending(status: SchemaChangeImpactStatus | undefined) {
  return status === SchemaChangeImpactStatus.WAITING || status === SchemaChangeImpactStatus.RUNNING;
}
