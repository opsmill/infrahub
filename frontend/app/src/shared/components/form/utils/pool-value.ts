import type { FormFieldValue } from "@/shared/components/form/type";

interface PoolAllocation {
  from_pool: { id: string; number?: number | null; allocatedKind?: string };
}

export function isPoolAllocation(value: FormFieldValue["value"]): value is PoolAllocation {
  return value !== null && typeof value === "object" && "from_pool" in value;
}

export function getAllocatedKind(value: FormFieldValue["value"]): string | undefined {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return undefined;
  return "from_pool" in value ? value.from_pool.allocatedKind : value.__typename;
}

export function getPoolNumber(value?: FormFieldValue): number | null {
  if (value?.source?.type !== "pool" || !isPoolAllocation(value.value)) return null;
  const { number } = value.value.from_pool;
  return typeof number === "number" ? number : null;
}
