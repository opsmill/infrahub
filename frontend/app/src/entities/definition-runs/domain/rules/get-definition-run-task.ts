export function getDefinitionRunTask(
  taskId: string | null | undefined,
  errors?: readonly { message: string }[]
): { taskId: string } {
  if (errors?.length) {
    throw new Error(errors.map((error) => error.message).join("; "));
  }
  if (!taskId) {
    throw new Error("No task returned");
  }

  return { taskId };
}
