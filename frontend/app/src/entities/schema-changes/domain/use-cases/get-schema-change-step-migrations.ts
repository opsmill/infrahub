import {
  type GetSchemaChangeStepMigrationsFromApiParams,
  getSchemaChangeStepMigrationsFromApi,
} from "@/entities/schema-changes/api/get-schema-change-step-migrations-from-api";
import { mapToStepMigrationPage } from "@/entities/schema-changes/api/schema-change.mappers";
import type {
  Page,
  SchemaChangeMigration,
} from "@/entities/schema-changes/domain/model/schema-change";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";
import {
  readSchemaChangeAt,
  type SchemaChangeLocationParams,
} from "@/entities/schema-changes/domain/use-cases/read-schema-change-at";

export type GetSchemaChangeStepMigrationsParams = SchemaChangeLocationParams &
  Omit<GetSchemaChangeStepMigrationsFromApiParams, "changeOffset" | "branchName"> & {
    stepId: string;
  };

export type GetSchemaChangeStepMigrationsResult = Page<SchemaChangeMigration>;

export type GetSchemaChangeStepMigrations = (
  params: GetSchemaChangeStepMigrationsParams
) => Promise<GetSchemaChangeStepMigrationsResult>;

export const getSchemaChangeStepMigrations: GetSchemaChangeStepMigrations = async ({
  branchName,
  schemaChangeId,
  offsetHint,
  lookupLimit,
  stepId,
  ...page
}) => {
  const { value } = await readSchemaChangeAt(
    { branchName, schemaChangeId, offsetHint, lookupLimit },
    async (changeOffset) => {
      const { data, errors } = await getSchemaChangeStepMigrationsFromApi({
        branchName,
        changeOffset,
        ...page,
      });
      throwOnGraphQLErrors(errors);

      const node = data?.InfrahubSchemaChange.edges[0]?.node;
      if (!node) return null;

      return {
        schemaChangeId: node.id,
        readValue: () => {
          const step = node.steps.edges[0]?.node;
          if (step?.id !== stepId) {
            throw new Error(`The schema change has no step ${stepId} at offset ${page.stepOffset}`);
          }
          return mapToStepMigrationPage(step.migrations);
        },
      };
    }
  );
  return value;
};
