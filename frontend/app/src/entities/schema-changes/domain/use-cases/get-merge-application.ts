import {
  type GetMergeApplicationFromApiParams,
  getMergeApplicationFromApi,
} from "@/entities/schema-changes/api/get-merge-application-from-api";
import { mapToMergeApplication } from "@/entities/schema-changes/api/merge-application.mappers";
import type { MergeApplication } from "@/entities/schema-changes/domain/model/merge-application";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

import { readCompleteConnection } from "./read-complete-connection";

type GetMergeApplicationParams = Omit<
  GetMergeApplicationFromApiParams,
  "stepsOffset" | "migrationsOffset" | "validationsOffset"
>;

async function readCompleteApplication(
  params: GetMergeApplicationParams
): Promise<MergeApplication | null> {
  const first = await readPage({ ...params, stepsOffset: 0 });
  if (!first) return null;
  const readSameApplication = async (pageParams: GetMergeApplicationFromApiParams) => {
    const application = await readPage(pageParams);
    if (application?.id !== first.id || application.updated_at !== first.updated_at) {
      throw new MergeApplicationReplacedError();
    }
    return application;
  };
  const [steps, final_validations] = await Promise.all([
    readCompleteConnection(
      first.steps,
      async (stepsOffset) =>
        (
          await readSameApplication({
            ...params,
            stepsOffset,
            validationsOffset: first.final_validations.count,
          })
        ).steps
    ),
    readCompleteConnection(
      first.final_validations,
      async (validationsOffset) =>
        (
          await readSameApplication({
            ...params,
            validationsOffset,
            stepsOffset: first.steps.count,
          })
        ).final_validations
    ),
  ]);
  const edges = await Promise.all(
    steps.edges.map(async ({ node }, stepsOffset) => {
      const migrations = await readCompleteConnection(node.migrations, async (migrationsOffset) => {
        const application = await readSameApplication({
          ...params,
          stepsOffset,
          stepsLimit: 1,
          migrationsOffset,
          validationsOffset: final_validations.count,
        });
        const step = application.steps.edges[0]?.node;
        if (step?.id !== node.id) throw new MergeApplicationReplacedError();
        return step.migrations;
      });
      return { node: { ...node, migrations } };
    })
  );
  return mapToMergeApplication({ ...first, steps: { ...steps, edges }, final_validations });
}

async function readPage(params: GetMergeApplicationFromApiParams) {
  const { data, errors } = await getMergeApplicationFromApi(params);
  throwOnGraphQLErrors(errors);
  return data?.InfrahubSchemaChangeMergeApplication;
}

class MergeApplicationReplacedError extends Error {
  constructor() {
    super("The latest merge changed while its details were loading. Try again.");
  }
}

export async function getMergeApplication(params: GetMergeApplicationParams) {
  try {
    return await readCompleteApplication(params);
  } catch (error) {
    if (!(error instanceof MergeApplicationReplacedError)) throw error;
    return readCompleteApplication(params);
  }
}
