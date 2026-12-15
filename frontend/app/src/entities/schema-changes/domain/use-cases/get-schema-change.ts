import {
  type GetSchemaChangeFromApiParams,
  getSchemaChangeFromApi,
} from "@/entities/schema-changes/api/get-schema-change-from-api";
import { mapToSchemaChangeDetail } from "@/entities/schema-changes/api/schema-change.mappers";
import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getSchemaChangeNode,
  throwOnGraphQLErrors,
} from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type GetSchemaChangeParams = GetSchemaChangeFromApiParams;

export type GetSchemaChangeResult = SchemaChangeDetail;

export type GetSchemaChange = (params: GetSchemaChangeParams) => Promise<GetSchemaChangeResult>;

export const getSchemaChange: GetSchemaChange = async (params) => {
  const { data, errors } = await getSchemaChangeFromApi(params);
  throwOnGraphQLErrors(errors);

  return mapToSchemaChangeDetail(getSchemaChangeNode(data, params));
};
