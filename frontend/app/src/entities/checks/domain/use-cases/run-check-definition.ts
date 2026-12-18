import {
  type RunCheckDefinitionFromApiParams,
  runCheckDefinitionFromApi,
} from "@/entities/checks/api/run-check-definition-from-api";
import { getDefinitionRunTask } from "@/entities/definition-runs/domain/rules/get-definition-run-task";

export type RunCheckDefinitionParams = RunCheckDefinitionFromApiParams;

export type RunCheckDefinition = (params: RunCheckDefinitionParams) => Promise<{ taskId: string }>;

export const runCheckDefinition: RunCheckDefinition = async (params) => {
  const { data, errors } = await runCheckDefinitionFromApi(params);

  return getDefinitionRunTask(data?.CoreCheckDefinitionRun?.task?.id, errors);
};
