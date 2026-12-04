import { getScheduledWorkflowsFromApi } from "@/entities/tasks/api/get-scheduled-workflows-from-api";
import type { TaskRequestOptions } from "@/entities/tasks/api/get-task-list-from-api";
import { toScheduledWorkflows } from "@/entities/tasks/api/scheduled-workflows.mappers";
import type { ScheduledWorkflow } from "@/entities/tasks/domain/model/scheduled-workflow";

export const getScheduledWorkflows = async (
  options?: TaskRequestOptions
): Promise<ScheduledWorkflow[]> => {
  const { data } = await getScheduledWorkflowsFromApi(options);

  return toScheduledWorkflows(data.InfrahubTaskScheduledWorkflows);
};
