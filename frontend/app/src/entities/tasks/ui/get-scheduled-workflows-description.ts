const DESCRIPTION = "Background flows that Infrahub runs on a schedule";

export function getScheduledWorkflowsDescription(windowHours: number | undefined): string {
  if (windowHours === undefined) return DESCRIPTION;

  return `${DESCRIPTION}, with their runs of the last ${windowHours} hours`;
}
