import {
  type GetMergeApplicationFromApiParams,
  getMergeApplicationFromApi,
} from "@/entities/schema-changes/api/get-merge-application-from-api";
import { mapToMergeApplication } from "@/entities/schema-changes/api/merge-application.mappers";
import type {
  MergeApplication,
  MergeApplicationStep,
} from "@/entities/schema-changes/domain/model/merge-application";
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

export interface GetMergeApplicationNextStepsParams
  extends Omit<GetMergeApplicationFromApiParams, "stepsOffset"> {
  applicationId: string;
  offsets: number[];
}

/**
 * The steps of the merge on the pages at these offsets, in their order. A page read from a later
 * merge that replaced this one adds no step.
 */
export type GetMergeApplicationNextSteps = (
  params: GetMergeApplicationNextStepsParams
) => Promise<MergeApplicationStep[]>;

export const getMergeApplicationNextSteps: GetMergeApplicationNextSteps = async ({
  applicationId,
  offsets,
  ...params
}) => {
  const pages = await Promise.all(
    offsets.map(async (stepsOffset) => {
      const application = await getMergeApplication({ ...params, stepsOffset });
      return application?.id === applicationId ? application.steps.items : [];
    })
  );
  return pages.flat();
};
