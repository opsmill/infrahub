import { getFailedSchemaLoadsFromApi } from "@/entities/schema-changes/api/get-failed-schema-loads-from-api";
import { mapToFailedSchemaLoads } from "@/entities/schema-changes/api/schema-change.mappers";
import type { FailedSchemaLoad, Page } from "@/entities/schema-changes/domain/model/schema-change";

export async function getFailedSchemaLoads(params: {
  branchName: string;
  limit: number;
  offset: number;
}): Promise<Page<FailedSchemaLoad>> {
  const { data } = await getFailedSchemaLoadsFromApi(params);
  const loads = data?.InfrahubSchemaChange;
  if (!loads) throw new Error("The failed schema loads response carried no data");

  return mapToFailedSchemaLoads(loads);
}
