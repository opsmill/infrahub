import {
  type GetSchemaChangeFromApiParams,
  getSchemaChangeFromApi,
} from "@/entities/schema-changes/api/get-schema-change-from-api";
import { mapToSchemaChangeDetail } from "@/entities/schema-changes/api/schema-change.mappers";
import type {
  Located,
  SchemaChangeDetail,
} from "@/entities/schema-changes/domain/model/schema-change";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";
import {
  readSchemaChangeAt,
  type SchemaChangeLocationParams,
} from "@/entities/schema-changes/domain/use-cases/read-schema-change-at";

export type GetSchemaChangeParams = SchemaChangeLocationParams &
  Omit<GetSchemaChangeFromApiParams, "offset" | "branchName">;

export type GetSchemaChangeResult = Located<SchemaChangeDetail>;

export type GetSchemaChange = (params: GetSchemaChangeParams) => Promise<GetSchemaChangeResult>;

export const getSchemaChange: GetSchemaChange = async ({
  branchName,
  schemaChangeId,
  offsetHint,
  lookupLimit,
  ...limits
}) => {
  return readSchemaChangeAt(
    { branchName, schemaChangeId, offsetHint, lookupLimit },
    async (offset) => {
      const { data, errors } = await getSchemaChangeFromApi({ branchName, offset, ...limits });
      throwOnGraphQLErrors(errors);

      const node = data?.InfrahubSchemaChange.edges[0]?.node;
      return node
        ? { schemaChangeId: node.id, readValue: () => mapToSchemaChangeDetail(node) }
        : null;
    }
  );
};
