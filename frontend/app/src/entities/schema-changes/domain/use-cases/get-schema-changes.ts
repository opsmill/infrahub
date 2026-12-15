import {
  type GetSchemaChangesFromApiParams,
  getSchemaChangesFromApi,
} from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { mapToSchemaChangeSummaryPage } from "@/entities/schema-changes/api/schema-change.mappers";
import type {
  Page,
  SchemaChangeSummary,
} from "@/entities/schema-changes/domain/model/schema-change";
import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";

export type GetSchemaChangesParams = GetSchemaChangesFromApiParams;

export type GetSchemaChangesResult = Page<SchemaChangeSummary>;

export type GetSchemaChanges = (params: GetSchemaChangesParams) => Promise<GetSchemaChangesResult>;

export function throwOnGraphQLErrors(errors: Array<{ message: string }> | undefined) {
  if (errors?.length) {
    throw new Error(errors.map((error) => error.message).join("; "));
  }
}

export interface SchemaChangeLocation {
  branchName: string;
  schemaChangeId: string;
}

/**
 * The schema change that a read by ID returned.
 * Throws SchemaChangeNotFoundError when the branch has no schema change with this ID.
 */
export function getSchemaChangeNode<TNode>(
  response: { InfrahubSchemaChange: { edges: Array<{ node: TNode }> } } | undefined,
  location: SchemaChangeLocation
): TNode {
  const node = response?.InfrahubSchemaChange.edges[0]?.node;
  if (!node) throw new SchemaChangeNotFoundError(location);
  return node;
}

export const getSchemaChanges: GetSchemaChanges = async (params) => {
  const { data, errors } = await getSchemaChangesFromApi(params);
  throwOnGraphQLErrors(errors);

  if (!data?.InfrahubSchemaChange) {
    throw new Error("The schema change response carried no data");
  }

  return mapToSchemaChangeSummaryPage(data.InfrahubSchemaChange);
};
