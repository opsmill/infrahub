import type { MergeApplicationResponse } from "@/entities/schema-changes/api/get-merge-application-from-api";
import {
  mapToMigration,
  mapToSchemaChangeOperation,
  mapToValidation,
  toDateTime,
} from "@/entities/schema-changes/api/schema-change.mappers";
import type { MergeApplication } from "@/entities/schema-changes/domain/model/merge-application";

type ApplicationWire = NonNullable<
  MergeApplicationResponse["InfrahubSchemaChangeMergeApplication"]
>;

export function mapToMergeApplication(wire: ApplicationWire): MergeApplication {
  return {
    id: wire.id,
    status: wire.status,
    branch: wire.branch,
    source_branch: wire.source_branch ?? null,
    at: toDateTime(wire.at),
    updated_at: toDateTime(wire.updated_at),
    error: wire.error ?? null,
    steps: {
      count: wire.steps.count,
      items: wire.steps.edges.map(({ node }) => ({
        id: node.id,
        direction: node.direction,
        status: node.status,
        error: node.error ?? null,
        summary: node.summary,
        schema_change: node.schema_change
          ? {
              id: node.schema_change.id,
              branch: node.schema_change.branch,
              version: node.schema_change.version ?? null,
            }
          : null,
        left_out_operations: node.left_out_operations.map(({ reason, operation }) => ({
          reason,
          operation: mapToSchemaChangeOperation(operation),
        })),
        migrations: {
          count: node.migrations.count,
          items: node.migrations.edges.map(({ node: migration }) => mapToMigration(migration)),
        },
      })),
    },
    final_validations: {
      count: wire.final_validations.count,
      items: wire.final_validations.edges.map(({ node }) => mapToValidation(node)),
    },
  };
}
