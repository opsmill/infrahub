export function getDefinitionRunTask(taskId: string | null | undefined): { taskId: string } {
  if (!taskId) {
    throw new Error("No task returned");
  }

  return { taskId };
}
