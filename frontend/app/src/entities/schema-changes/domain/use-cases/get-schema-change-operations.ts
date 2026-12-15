import {
  type GetSchemaChangeOperationsFromApiParams,
  getSchemaChangeOperationsFromApi,
} from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { mapToSchemaChangeOperationPage } from "@/entities/schema-changes/api/schema-change.mappers";
import type {
  Page,
  SchemaChangeOperationWithMigrationCount,
} from "@/entities/schema-changes/domain/model/schema-change";
import {
  getSchemaChangeNode,
  throwOnGraphQLErrors,
} from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type GetSchemaChangeOperationsParams = GetSchemaChangeOperationsFromApiParams;

export type GetSchemaChangeOperationsResult = Page<SchemaChangeOperationWithMigrationCount>;

export type GetSchemaChangeOperations = (
  params: GetSchemaChangeOperationsParams
) => Promise<GetSchemaChangeOperationsResult>;

export const getSchemaChangeOperations: GetSchemaChangeOperations = async (params) => {
  const { data, errors } = await getSchemaChangeOperationsFromApi(params);
  throwOnGraphQLErrors(errors);

  return mapToSchemaChangeOperationPage(getSchemaChangeNode(data, params).operations);
};
