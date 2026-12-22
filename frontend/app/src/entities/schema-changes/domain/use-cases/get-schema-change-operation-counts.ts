import {
  type GetSchemaChangeOperationCountsFromApiParams,
  getSchemaChangeOperationCountsFromApi,
} from "@/entities/schema-changes/api/get-schema-change-operation-counts-from-api";

export interface GetSchemaChangeOperationCountsParams
  extends GetSchemaChangeOperationCountsFromApiParams {
  /** How many schema changes one request asks for, at most the largest page the API serves. */
  pageSize: number;
}

/** The number of operations of each schema change, by its ID. */
export type GetSchemaChangeOperationCounts = (
  params: GetSchemaChangeOperationCountsParams
) => Promise<Map<string, number>>;

export const getSchemaChangeOperationCounts: GetSchemaChangeOperationCounts = async ({
  branchName,
  schemaChangeIds,
  pageSize,
}) => {
  const pages = Array.from({ length: Math.ceil(schemaChangeIds.length / pageSize) }, (_, index) =>
    schemaChangeIds.slice(index * pageSize, (index + 1) * pageSize)
  );
  const responses = await Promise.all(
    pages.map((ids) => getSchemaChangeOperationCountsFromApi({ branchName, schemaChangeIds: ids }))
  );

  return new Map(
    responses.flatMap(({ data, errors }) => {
      if (errors?.length) throw new Error(errors.map((error) => error.message).join("; "));
      return (data?.InfrahubSchemaChange.edges ?? []).map(({ node }): [string, number] => [
        node.id,
        node.operations.count,
      ]);
    })
  );
};
