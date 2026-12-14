export interface SchemaChangeListKeyParams {
  branchName: string;
  limit: number;
  offset: number;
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

export const schemaChangesQueryKeys = {
  all: ["schema-changes"] as const,
  lists: ({ branchName }: Pick<SchemaChangeListKeyParams, "branchName">) =>
    [...schemaChangesQueryKeys.all, "list", { branchName }] as const,
  list: ({ branchName, ...page }: SchemaChangeListKeyParams) =>
    [...schemaChangesQueryKeys.lists({ branchName }), page] as const,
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
