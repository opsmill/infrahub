import {
  type GetSchemaChangesFromApiParams,
  getSchemaChangesFromApi,
} from "@/entities/schema-changes/api/get-schema-changes-from-api";
import { mapToSchemaChangeSummaryPage } from "@/entities/schema-changes/api/schema-change.mappers";
import type { SchemaChangeHistoryPage } from "@/entities/schema-changes/domain/model/schema-change";
import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";

export type GetSchemaChangesParams = GetSchemaChangesFromApiParams;

export type GetSchemaChangesResult = SchemaChangeHistoryPage;

export type GetSchemaChanges = (params: GetSchemaChangesParams) => Promise<GetSchemaChangesResult>;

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
  const { data } = await getSchemaChangesFromApi(params);

  if (!data?.InfrahubSchemaChange) {
    throw new Error("The schema change response carried no data");
  }

  return mapToSchemaChangeSummaryPage(data);
};
