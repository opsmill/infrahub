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

import { readCompleteConnection } from "./read-complete-connection";

export type GetSchemaChangeOperationsParams = GetSchemaChangeOperationsFromApiParams;

export type GetSchemaChangeOperationsResult = Page<SchemaChangeOperationWithMigrationCount>;

export type GetSchemaChangeOperations = (
  params: GetSchemaChangeOperationsParams
) => Promise<GetSchemaChangeOperationsResult>;

export const getSchemaChangeOperations: GetSchemaChangeOperations = async (params) => {
  const { data, errors } = await getSchemaChangeOperationsFromApi(params);
  throwOnGraphQLErrors(errors);

  const operations = getSchemaChangeNode(data, params).operations;
  const edges = await Promise.all(
    operations.edges.map(async ({ node }, index) => {
      const migrations = await readCompleteConnection(
        node.migrations,
        async (migrationStatusesOffset) => {
          const page = await getSchemaChangeOperationsFromApi({
            ...params,
            limit: 1,
            offset: (params.offset ?? 0) + index,
            migrationStatusesOffset,
          });
          throwOnGraphQLErrors(page.errors);
          const operation = getSchemaChangeNode(page.data, params).operations.edges[0]?.node;
          if (operation?.position !== node.position)
            throw new Error("The operation changed while reading its migrations.");
          return operation.migrations;
        }
      );
      return { node: { ...node, migrations } };
    })
  );
  return mapToSchemaChangeOperationPage({ ...operations, edges });
};
