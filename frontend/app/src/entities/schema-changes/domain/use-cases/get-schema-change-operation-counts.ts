import {
  type GetSchemaChangeOperationCountsFromApiParams,
  getSchemaChangeOperationCountsFromApi,
} from "@/entities/schema-changes/api/get-schema-change-operation-counts-from-api";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type GetSchemaChangeOperationCountsParams = GetSchemaChangeOperationCountsFromApiParams;

/** The number of operations of each schema change, by its ID. */
export type GetSchemaChangeOperationCounts = (
  params: GetSchemaChangeOperationCountsParams
) => Promise<Map<string, number>>;

export const getSchemaChangeOperationCounts: GetSchemaChangeOperationCounts = async (params) => {
  const { data, errors } = await getSchemaChangeOperationCountsFromApi(params);
  throwOnGraphQLErrors(errors);

  return new Map(
    (data?.InfrahubSchemaChange.edges ?? []).map(({ node }) => [node.id, node.operations.count])
  );
};
