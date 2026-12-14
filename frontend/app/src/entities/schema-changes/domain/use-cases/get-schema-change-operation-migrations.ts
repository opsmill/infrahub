import {
  type GetSchemaChangeOperationMigrationsFromApiParams,
  getSchemaChangeOperationMigrationsFromApi,
} from "@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api";
import { mapToOperationMigrationPage } from "@/entities/schema-changes/api/schema-change.mappers";
import type {
  OperationMigration,
  Page,
} from "@/entities/schema-changes/domain/model/schema-change";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";
import {
  readSchemaChangeAt,
  type SchemaChangeLocationParams,
} from "@/entities/schema-changes/domain/use-cases/read-schema-change-at";

export type GetSchemaChangeOperationMigrationsParams = SchemaChangeLocationParams &
  Omit<
    GetSchemaChangeOperationMigrationsFromApiParams,
    "changeOffset" | "operationOffset" | "branchName"
  > & {
    position: number;
  };

export type GetSchemaChangeOperationMigrationsResult = Page<OperationMigration>;

export type GetSchemaChangeOperationMigrations = (
  params: GetSchemaChangeOperationMigrationsParams
) => Promise<GetSchemaChangeOperationMigrationsResult>;

export const getSchemaChangeOperationMigrations: GetSchemaChangeOperationMigrations = async ({
  branchName,
  schemaChangeId,
  offsetHint,
  lookupLimit,
  position,
  ...page
}) => {
  const { value } = await readSchemaChangeAt(
    { branchName, schemaChangeId, offsetHint, lookupLimit },
    async (changeOffset) => {
      const { data, errors } = await getSchemaChangeOperationMigrationsFromApi({
        branchName,
        changeOffset,
        // Operations page in the order of their position, which counts from 0.
        operationOffset: position,
        ...page,
      });
      throwOnGraphQLErrors(errors);

      const node = data?.InfrahubSchemaChange.edges[0]?.node;
      if (!node) return null;

      return {
        schemaChangeId: node.id,
        readValue: () => {
          const operation = node.operations.edges[0]?.node;
          if (operation?.position !== position) {
            throw new Error(`The schema change has no operation at position ${position}`);
          }
          return mapToOperationMigrationPage(operation.migrations);
        },
      };
    }
  );
  return value;
};
