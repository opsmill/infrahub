import type { FormMetadataValue, FormOwnersValue } from "@/shared/components/form/type";

import type { DataLineage, Ownership } from "@/entities/nodes/object/domain/model/node-metadata";

export function getMetadataDefaultValue(lineage: DataLineage | undefined): FormMetadataValue {
  if (!lineage) return { owners: { status: "not-set" }, sources: { nodes: [], deletedIds: [] } };
  return { owners: getOwnOwners(lineage.ownership), sources: lineage.sources };
}

function getOwnOwners(ownership: Ownership | null): FormOwnersValue {
  if (!ownership || ownership.status === "not-set" || ownership.origin.from !== "self") {
    return { status: "not-set" };
  }

  if (ownership.status === "no-owner") return { status: "no-owner" };

  return { status: "has-owners", owners: ownership.owners };
}
