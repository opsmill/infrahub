import {
  type GetSchemaChangeOperationMigrationsFromApiParams,
  getSchemaChangeOperationMigrationsFromApi,
} from "@/entities/schema-changes/api/get-schema-change-operation-migrations-from-api";
import { mapToOperationMigrationPage } from "@/entities/schema-changes/api/schema-change.mappers";
import type {
  OperationMigration,
  Page,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  getSchemaChangeNode,
  throwOnGraphQLErrors,
} from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type GetSchemaChangeOperationMigrationsParams = Omit<
  GetSchemaChangeOperationMigrationsFromApiParams,
  "operationOffset"
> & {
  position: number;
};

export type GetSchemaChangeOperationMigrationsResult = Page<OperationMigration>;

export type GetSchemaChangeOperationMigrations = (
  params: GetSchemaChangeOperationMigrationsParams
) => Promise<GetSchemaChangeOperationMigrationsResult>;

export const getSchemaChangeOperationMigrations: GetSchemaChangeOperationMigrations = async ({
  position,
  ...params
}) => {
  const { data, errors } = await getSchemaChangeOperationMigrationsFromApi({
    ...params,
    // Operations page in the order of their position, which counts from 0.
    operationOffset: position,
  });
  throwOnGraphQLErrors(errors);

  const operation = getSchemaChangeNode(data, params).operations.edges[0]?.node;
  if (operation?.position !== position) {
    throw new Error(`The schema change has no operation at position ${position}`);
  }
  return mapToOperationMigrationPage(operation.migrations);
};
