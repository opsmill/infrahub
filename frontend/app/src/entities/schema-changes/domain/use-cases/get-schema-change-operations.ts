import {
  type GetSchemaChangeOperationsFromApiParams,
  getSchemaChangeOperationsFromApi,
} from "@/entities/schema-changes/api/get-schema-change-operations-from-api";
import { mapToSchemaChangeOperationPage } from "@/entities/schema-changes/api/schema-change.mappers";
import type {
  Located,
  Page,
  SchemaChangeOperationWithMigrationCount,
} from "@/entities/schema-changes/domain/model/schema-change";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";
import {
  readSchemaChangeAt,
  type SchemaChangeLocationParams,
} from "@/entities/schema-changes/domain/use-cases/read-schema-change-at";

export type GetSchemaChangeOperationsParams = SchemaChangeLocationParams &
  Omit<GetSchemaChangeOperationsFromApiParams, "changeOffset" | "branchName">;

export type GetSchemaChangeOperationsResult = Located<
  Page<SchemaChangeOperationWithMigrationCount>
>;

export type GetSchemaChangeOperations = (
  params: GetSchemaChangeOperationsParams
) => Promise<GetSchemaChangeOperationsResult>;

export const getSchemaChangeOperations: GetSchemaChangeOperations = async ({
  branchName,
  schemaChangeId,
  offsetHint,
  lookupLimit,
  ...page
}) => {
  return readSchemaChangeAt(
    { branchName, schemaChangeId, offsetHint, lookupLimit },
    async (changeOffset) => {
      const { data, errors } = await getSchemaChangeOperationsFromApi({
        branchName,
        changeOffset,
        ...page,
      });
      throwOnGraphQLErrors(errors);

      const node = data?.InfrahubSchemaChange.edges[0]?.node;
      return node
        ? {
            schemaChangeId: node.id,
            readValue: () => mapToSchemaChangeOperationPage(node.operations),
          }
        : null;
    }
  );
};
