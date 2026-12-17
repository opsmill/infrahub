import {
  type RunCheckDefinitionFromApiParams,
  runCheckDefinitionFromApi,
} from "@/entities/checks/api/run-check-definition-from-api";

export type RunCheckDefinitionParams = RunCheckDefinitionFromApiParams;

export type RunCheckDefinition = (params: RunCheckDefinitionParams) => Promise<{ taskId: string }>;

export const runCheckDefinition: RunCheckDefinition = async (params) => {
  const { data, errors } = await runCheckDefinitionFromApi(params);

  if (errors) {
    throw new Error(errors.map((e) => e.message).join("; "));
  }

  const taskId = data?.CoreCheckDefinitionRun?.task?.id;
  if (!taskId) {
    throw new Error("No task returned");
  }

  return { taskId };
};
