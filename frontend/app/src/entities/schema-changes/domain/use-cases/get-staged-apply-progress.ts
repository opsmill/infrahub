import { SchemaChangeMigrationStatus } from "@/shared/api/graphql/generated/types";

import { getStagedApplyProgressFromApi } from "@/entities/schema-changes/api/get-schema-change-step-migrations-from-api";
import type { GetSchemaChangeStepMigrationsParams } from "@/entities/schema-changes/domain/use-cases/get-schema-change-step-migrations";
import {
  getSchemaChangeNode,
  throwOnGraphQLErrors,
} from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

import { readCompleteConnection } from "./read-complete-connection";

export async function getStagedApplyProgress({
  stepId,
  ...params
}: GetSchemaChangeStepMigrationsParams) {
  const readPage = async (offset: number) => {
    const { data, errors } = await getStagedApplyProgressFromApi({ ...params, offset });
    throwOnGraphQLErrors(errors);
    const step = getSchemaChangeNode(data, params).steps.edges[0]?.node;
    if (step?.id !== stepId)
      throw new Error("The running apply changed while loading its progress.");
    return step.migrations;
  };
  const page = await readCompleteConnection(await readPage(0), readPage);
  return {
    done: page.edges.filter(({ node }) => node.status === SchemaChangeMigrationStatus.APPLIED)
      .length,
    total: page.count,
  };
}
