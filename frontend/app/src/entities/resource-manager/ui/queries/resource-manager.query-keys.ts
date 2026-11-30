import type {
  NumberPoolAllocationFilters,
  NumberPoolDivisionSelector,
} from "@/entities/resource-manager/domain/model/number-pool";

export interface IpPoolKeysParams {
  poolId: string;
  branchName: string;
  atDate?: Date | null;
}

export interface IpPoolUtilizationKeysParams extends IpPoolKeysParams {
  weightedKinds: string[];
}

export interface IpPoolAllocationsKeysParams extends IpPoolKeysParams {
  resourceId: string;
  branchName: string;
  atDate?: Date | null;
}

export interface NumberPoolKeysParams {
  poolId: string;
  branchName: string;
  atDate?: Date | null;
}

export interface NumberPoolUtilizationKeysParams {
  poolId: string;
  division?: NumberPoolDivisionSelector;
  branchName: string;
  atDate?: Date | null;
}

export interface NumberPoolDivisionsKeysParams {
  poolId: string;
  branchName: string;
  atDate?: Date | null;
}

export interface NumberPoolAllocationsKeysParams extends NumberPoolAllocationFilters {
  poolId: string;
  rangeId?: string;
  division?: NumberPoolDivisionSelector;
  branchName: string;
  atDate?: Date | null;
}

export interface NumberPoolsKeysParams {
  branchName: string;
  atDate?: Date | null;
  objectKinds: Array<string>;
}

export const resourceManagerQueryKeys = {
  all: ["resource-manager"] as const,
<<<<<<< HEAD
  ipPool: (params: IpPoolKeysParams) =>
    [...resourceManagerQueryKeys.all, "ip-pool", params] as const,
  ipPoolUtilization: (params: IpPoolUtilizationKeysParams) =>
    [...resourceManagerQueryKeys.all, "ip-pool-utilization", params] as const,
  ipPoolAllocations: (params: IpPoolAllocationsKeysParams) =>
    [...resourceManagerQueryKeys.all, "ip-pool-allocations", params] as const,
=======
  utilization: (params: ResourceUtilizationKeysParams) =>
    [
      ...resourceManagerQueryKeys.all,
      "utilization",
      params.poolId,
      params.branchName,
      params.atDate,
    ] as const,
  allocated: (params: ResourceAllocatedKeysParams) =>
    [
      ...resourceManagerQueryKeys.all,
      "allocated",
      params.poolId,
      params.resourceId,
      params.limit,
      params.offset,
      params.branchName,
      params.atDate,
    ] as const,
>>>>>>> origin/stable
  numberPool: (params: NumberPoolKeysParams) =>
    [
      ...resourceManagerQueryKeys.all,
      "number-pool",
      params.poolId,
      params.branchName,
      params.atDate,
    ] as const,
  numberPoolUtilization: (params: NumberPoolUtilizationKeysParams) =>
    [
      ...resourceManagerQueryKeys.all,
      "number-pool-utilization",
      params.poolId,
      params.division ?? null,
      params.branchName,
      params.atDate,
    ] as const,
  numberPoolDivisions: (params: NumberPoolDivisionsKeysParams) =>
    [
      ...resourceManagerQueryKeys.all,
      "number-pool-divisions",
      params.poolId,
      params.branchName,
      params.atDate,
    ] as const,
  numberPoolAllocations: (params: NumberPoolAllocationsKeysParams) =>
    [
      ...resourceManagerQueryKeys.all,
      "number-pool-allocations",
      params.poolId,
      params.rangeId ?? null,
      params.division ?? null,
      params.branch ?? null,
      params.provenance ?? null,
      params.branchName,
      params.atDate,
    ] as const,
  numberPoolAllocationCount: (params: NumberPoolAllocationsKeysParams) =>
    [
      ...resourceManagerQueryKeys.all,
      "number-pool-allocation-count",
      params.poolId,
      params.rangeId ?? null,
      params.division ?? null,
      params.branch ?? null,
      params.provenance ?? null,
      params.branchName,
      params.atDate,
    ] as const,
  numberPools: (params: NumberPoolsKeysParams) =>
    [
      ...resourceManagerQueryKeys.all,
      "number-pools",
      params.branchName,
      params.atDate,
      params.objectKinds,
    ] as const,
};
