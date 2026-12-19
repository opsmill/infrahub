import {
  type GetSchemaChangesToMergeFromApiParams,
  getSchemaChangesToMergeFromApi,
} from "@/entities/schema-changes/api/get-schema-changes-to-merge-from-api";
import { mapToSchemaChangeSummaryPage } from "@/entities/schema-changes/api/schema-change.mappers";
import type { SchemaChangeHistoryPage } from "@/entities/schema-changes/domain/model/schema-change";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type GetSchemaChangesToMerge = (
  params: GetSchemaChangesToMergeFromApiParams
) => Promise<SchemaChangeHistoryPage>;

/** One page of the schema changes that a merge of the branch applies to the default branch. */
export const getSchemaChangesToMerge: GetSchemaChangesToMerge = async (params) => {
  const { data, errors } = await getSchemaChangesToMergeFromApi(params);
  throwOnGraphQLErrors(errors);

  if (!data?.InfrahubSchemaChange) {
    throw new Error("The schema change response carried no data");
  }

  return mapToSchemaChangeSummaryPage(data);
};
