import {
  type GetMergeApplicationFromApiParams,
  getMergeApplicationFromApi,
} from "@/entities/schema-changes/api/get-merge-application-from-api";
import { mapToMergeApplication } from "@/entities/schema-changes/api/merge-application.mappers";
import type { MergeApplication } from "@/entities/schema-changes/domain/model/merge-application";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

export type GetMergeApplicationParams = GetMergeApplicationFromApiParams;

/** The last merge of the branch into the default branch, or null when the branch never tried to merge. */
export type GetMergeApplication = (
  params: GetMergeApplicationParams
) => Promise<MergeApplication | null>;

export const getMergeApplication: GetMergeApplication = async (params) => {
  const { data, errors } = await getMergeApplicationFromApi(params);
  throwOnGraphQLErrors(errors);

  const application = data?.InfrahubSchemaChangeMergeApplication;
  return application ? mapToMergeApplication(application) : null;
};
