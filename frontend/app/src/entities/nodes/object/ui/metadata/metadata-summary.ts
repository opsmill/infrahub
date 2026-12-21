import type {
  FormBulkMetadataValue,
  FormMetadataValue,
  FormOwnersValue,
  MetadataChoices,
  OwnerChoices,
} from "@/shared/components/form/type";

import type { MetadataNodes, Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import type { MetadataChanges } from "@/entities/nodes/object/ui/metadata/use-metadata";

type InheritedOwnership = Exclude<Ownership, { status: "not-set" }>;

export type OwnersSummary =
  | { status: "unchanged" }
  | { status: "none"; label: string; description: string }
  | { status: "own"; owners: MetadataNodes }
  | { status: "own-no-owner" }
  | { status: "inherited"; ownership: InheritedOwnership };

export type SourcesSummary = { status: "unchanged" } | { status: "set"; sources: MetadataNodes };

export interface MetadataSummary {
  owners: OwnersSummary;
  sources: SourcesSummary;
  changes: MetadataChanges;
}

const NO_NODES: MetadataNodes = { nodes: [], deletedIds: [] };

interface MetadataSummaryParams {
  metadata: FormMetadataValue | undefined;
  ownership: Ownership | null;
  metadataChoices: MetadataChoices;
  changes: MetadataChanges;
}

export function metadataSummary({
  metadata,
  ownership,
  metadataChoices,
  changes,
}: MetadataSummaryParams): MetadataSummary {
  return {
    owners: ownersSummary({ owners: metadata?.owners, ownership, choices: metadataChoices.owners }),
    sources: { status: "set", sources: metadata?.sources ?? NO_NODES },
    changes,
  };
}

interface BulkMetadataSummaryParams {
  metadata: FormBulkMetadataValue;
  metadataChoices: MetadataChoices;
}

export function bulkMetadataSummary({
  metadata: { owners, sources },
  metadataChoices,
}: BulkMetadataSummaryParams): MetadataSummary {
  return {
    owners:
      owners.operation === "leave-unchanged"
        ? { status: "unchanged" }
        : ownersSummary({ owners: owners.value, ownership: null, choices: metadataChoices.owners }),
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
