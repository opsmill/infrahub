import type {
  FormBulkLineageMetadataValue,
  FormLineageMetadataValue,
  FormOwnersValue,
  LineageMetadataChoices,
  OwnerChoices,
} from "@/shared/components/form/type";

import {
  EMPTY_LINEAGE_METADATA_NODES,
  type LineageMetadataNodes,
  type Ownership,
} from "@/entities/nodes/object/domain/model/node-metadata";

type InheritedOwnership = Exclude<Ownership, { status: "not-set" }>;

export interface LineageMetadataChanges {
  owners: boolean;
  sources: boolean;
}

export type OwnersSummary =
  | { status: "unchanged" }
  | { status: "none"; label: string; description: string }
  | { status: "own"; owners: LineageMetadataNodes }
  | { status: "own-no-owner" }
  | { status: "inherited"; ownership: InheritedOwnership };

export type SourcesSummary =
  | { status: "unchanged" }
  | { status: "set"; sources: LineageMetadataNodes };

export interface LineageMetadataSummary {
  owners: OwnersSummary;
  sources: SourcesSummary;
  changes: LineageMetadataChanges;
}

interface LineageMetadataSummaryParams {
  metadata: FormLineageMetadataValue | undefined;
  ownership: Ownership | null;
  lineageMetadataChoices: LineageMetadataChoices;
  changes: LineageMetadataChanges;
}

export function lineageMetadataSummary({
  metadata,
  ownership,
  lineageMetadataChoices,
  changes,
}: LineageMetadataSummaryParams): LineageMetadataSummary {
  return {
    owners: ownersSummary({
      owners: metadata?.owners,
      ownership,
      choices: lineageMetadataChoices.owners,
    }),
    sources: { status: "set", sources: metadata?.sources ?? EMPTY_LINEAGE_METADATA_NODES },
    changes,
  };
}

interface BulkLineageMetadataSummaryParams {
  metadata: FormBulkLineageMetadataValue;
  lineageMetadataChoices: LineageMetadataChoices;
}

export function bulkLineageMetadataSummary({
  metadata: { owners, sources },
  lineageMetadataChoices,
}: BulkLineageMetadataSummaryParams): LineageMetadataSummary {
  return {
    owners:
      owners.operation === "leave-unchanged"
        ? { status: "unchanged" }
        : ownersSummary({
            owners: owners.value,
            ownership: null,
            choices: lineageMetadataChoices.owners,
          }),
    sources:
      sources.operation === "leave-unchanged"
        ? { status: "unchanged" }
        : { status: "set", sources: sources.value },
    changes: {
      owners: owners.operation === "set",
      sources: sources.operation === "set",
    },
  };
}

interface OwnersSummaryParams {
  owners: FormOwnersValue | undefined;
  ownership: Ownership | null;
  choices: OwnerChoices;
}

function ownersSummary({ owners, ownership, choices }: OwnersSummaryParams): OwnersSummary {
  if (owners?.status === "has-owners") return { status: "own", owners: owners.owners };
  if (owners?.status === "no-owner") return { status: "own-no-owner" };
  if (isInherited(ownership)) return { status: "inherited", ownership };
  return {
    status: "none",
    label: choices.labels["not-set"],
    description: choices.notSetDescription,
  };
}

function isInherited(ownership: Ownership | null): ownership is InheritedOwnership {
  return !!ownership && ownership.status !== "not-set" && ownership.origin.from !== "self";
}
