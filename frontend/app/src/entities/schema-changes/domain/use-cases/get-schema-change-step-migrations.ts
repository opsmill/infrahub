import {
  type GetSchemaChangeStepMigrationsFromApiParams,
  getSchemaChangeStepMigrationsFromApi,
} from "@/entities/schema-changes/api/get-schema-change-step-migrations-from-api";
import { mapToStepMigrationPage } from "@/entities/schema-changes/api/schema-change.mappers";
import type {
  Page,
  SchemaChangeMigration,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  getSchemaChangeNode,
  throwOnGraphQLErrors,
} from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type GetSchemaChangeStepMigrationsParams = GetSchemaChangeStepMigrationsFromApiParams & {
  stepId: string;
};

export type GetSchemaChangeStepMigrationsResult = Page<SchemaChangeMigration>;

export type GetSchemaChangeStepMigrations = (
  params: GetSchemaChangeStepMigrationsParams
) => Promise<GetSchemaChangeStepMigrationsResult>;

export const getSchemaChangeStepMigrations: GetSchemaChangeStepMigrations = async ({
  stepId,
  ...params
}) => {
  const { data, errors } = await getSchemaChangeStepMigrationsFromApi(params);
  throwOnGraphQLErrors(errors);

  const step = getSchemaChangeNode(data, params).steps.edges[0]?.node;
  if (step?.id !== stepId) {
    throw new Error(`The schema change has no step ${stepId} at offset ${params.stepOffset}`);
  }
  return mapToStepMigrationPage(step.migrations);
};
