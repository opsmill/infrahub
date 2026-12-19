export interface SchemaChangeListKeyParams {
  branchName: string;
  limit: number;
}

export interface BranchKeyParams {
  branchName: string;
}

export interface SchemaChangeKeyParams {
  branchName: string;
  schemaChangeId: string;
}

export interface SchemaChangePageKeyParams extends SchemaChangeKeyParams {
  limit: number;
  offset: number;
}

export interface SchemaChangeOperationMigrationsKeyParams extends SchemaChangePageKeyParams {
  position: number;
}

export interface SchemaChangeStepMigrationsKeyParams extends SchemaChangePageKeyParams {
  stepId: string;
}

export interface StagedSchemaChangeKeyParams {
  branchName: string;
}

export interface BeforeMergeKeyParams {
  branchName: string;
}

export interface BeforeMergeNextPagesKeyParams extends BeforeMergeKeyParams {
  resultId: string | undefined;
  status: string | undefined;
  calculatedAt: string | undefined;
  offsets: number[];
}

export interface MergeApplicationNextStepsKeyParams extends BeforeMergeKeyParams {
  applicationId: string | undefined;
  status: string | undefined;
  updatedAt: string | undefined;
  offsets: number[];
}

export interface BeforeMergeFailingNodesKeyParams extends BeforeMergeKeyParams {
  resultId: string;
  stepPosition: number;
  validationPosition: number;
  offset: number;
}

export interface BeforeMergeDataFailingNodesKeyParams extends BeforeMergeKeyParams {
  resultId: string;
  validationPosition: number;
  offset: number;
}

export interface OperationCountsKeyParams {
  branchName: string;
  schemaChangeIds: string[];
}

export interface ApplyProgressKeyParams extends SchemaChangeKeyParams {
  stepId: string;
}

export const schemaChangesQueryKeys = {
  all: ["schema-changes"] as const,
  staged: (params: StagedSchemaChangeKeyParams) =>
    [...schemaChangesQueryKeys.all, "staged", params] as const,
  beforeMerge: (params: BeforeMergeKeyParams) =>
    [...schemaChangesQueryKeys.all, "before-merge", params] as const,
  beforeMergeNextSteps: ({ branchName, ...result }: BeforeMergeNextPagesKeyParams) =>
    [...schemaChangesQueryKeys.beforeMerge({ branchName }), "next-steps", result] as const,
  beforeMergeNextDataValidations: ({ branchName, ...result }: BeforeMergeNextPagesKeyParams) =>
    [
      ...schemaChangesQueryKeys.beforeMerge({ branchName }),
      "next-data-validations",
      result,
    ] as const,
  mergeApplication: (params: BeforeMergeKeyParams) =>
    [...schemaChangesQueryKeys.all, "merge-application", params] as const,
  mergeApplicationNextSteps: ({ branchName, ...application }: MergeApplicationNextStepsKeyParams) =>
    [
      ...schemaChangesQueryKeys.mergeApplication({ branchName }),
      "next-steps",
      application,
    ] as const,
  beforeMergeFailingNodes: ({ branchName, ...page }: BeforeMergeFailingNodesKeyParams) =>
    [...schemaChangesQueryKeys.beforeMerge({ branchName }), "failing-nodes", page] as const,
  beforeMergeDataFailingNodes: ({ branchName, ...page }: BeforeMergeDataFailingNodesKeyParams) =>
    [...schemaChangesQueryKeys.beforeMerge({ branchName }), "data-failing-nodes", page] as const,
  applyProgress: ({ stepId, ...params }: ApplyProgressKeyParams) =>
    [...schemaChangesQueryKeys.schemaChange(params), "apply-progress", { stepId }] as const,
  operationCounts: (params: OperationCountsKeyParams) =>
    [...schemaChangesQueryKeys.all, "operation-counts", params] as const,
  list: (params: SchemaChangeListKeyParams) =>
    [...schemaChangesQueryKeys.all, "list", params] as const,
  listToMerge: (params: SchemaChangeListKeyParams) =>
    [...schemaChangesQueryKeys.all, "list-to-merge", params] as const,
  schemaVersion: (params: BranchKeyParams) =>
    [...schemaChangesQueryKeys.all, "schema-version", params] as const,
  schemaChange: (params: SchemaChangeKeyParams) =>
    [...schemaChangesQueryKeys.all, "schema-change", params] as const,
  detail: (params: SchemaChangeKeyParams) =>
    [...schemaChangesQueryKeys.schemaChange(params), "detail"] as const,
  operations: ({ limit, offset, ...params }: SchemaChangePageKeyParams) =>
    [...schemaChangesQueryKeys.schemaChange(params), "operations", { limit, offset }] as const,
  operationMigrations: ({
    position,
    limit,
    offset,
    ...params
  }: SchemaChangeOperationMigrationsKeyParams) =>
    [
      ...schemaChangesQueryKeys.schemaChange(params),
      "operation-migrations",
      { position, limit, offset },
    ] as const,
  stepMigrations: ({ stepId, limit, offset, ...params }: SchemaChangeStepMigrationsKeyParams) =>
    [
      ...schemaChangesQueryKeys.schemaChange(params),
      "step-migrations",
      { stepId, limit, offset },
    ] as const,
} as const;
