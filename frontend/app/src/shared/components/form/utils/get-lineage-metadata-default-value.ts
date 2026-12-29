import type { FormLineageMetadataValue, FormOwnersValue } from "@/shared/components/form/type";

import {
  EMPTY_LINEAGE_METADATA_NODES,
  type LineageMetadata,
  type Ownership,
} from "@/entities/nodes/object/domain/model/node-metadata";

export function getLineageMetadataDefaultValue(
  lineage: LineageMetadata | undefined
): FormLineageMetadataValue {
  if (!lineage) return { owners: { status: "not-set" }, sources: EMPTY_LINEAGE_METADATA_NODES };
  return { owners: getOwnOwners(lineage.ownership), sources: lineage.sources };
}

function getOwnOwners(ownership: Ownership | null): FormOwnersValue {
  if (!ownership || ownership.status === "not-set" || ownership.origin.from !== "self") {
    return { status: "not-set" };
  }

  if (ownership.status === "no-owner") return { status: "no-owner" };

  return { status: "has-owners", owners: ownership.owners };
}
