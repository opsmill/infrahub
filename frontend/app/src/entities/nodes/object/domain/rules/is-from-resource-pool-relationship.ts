import { FROM_RESOURCE_POOL_SUFFIX } from "@/entities/resource-manager/domain/model/pool";

export function isFromResourcePoolRelationship(name: string): boolean {
  return name.endsWith(FROM_RESOURCE_POOL_SUFFIX);
}
