import {
  type GetStagedSchemaChangeFromApiParams,
  getStagedSchemaChangeFromApi,
} from "@/entities/schema-changes/api/get-staged-schema-change-from-api";
import { mapToStagedSchemaChange } from "@/entities/schema-changes/api/schema-change.mappers";
import type { StagedSchemaChange } from "@/entities/schema-changes/domain/model/staged-schema-change";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type GetStagedSchemaChangeParams = GetStagedSchemaChangeFromApiParams;

/** The schema change staged on the branch, or null when the branch stages none. */
export type GetStagedSchemaChange = (
  params: GetStagedSchemaChangeParams
) => Promise<StagedSchemaChange | null>;

export const getStagedSchemaChange: GetStagedSchemaChange = async (params) => {
  const { data, errors } = await getStagedSchemaChangeFromApi(params);
  throwOnGraphQLErrors(errors);

  const node = data?.InfrahubSchemaChange.edges[0]?.node;
  return node ? mapToStagedSchemaChange(node) : null;
};
