import type React from "react";

import { Skeleton } from "@/shared/components/loading/skeleton";

import type { LineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";
import { TargetLineageMetadataDisclosure } from "@/entities/nodes/object/ui/metadata/target-lineage-metadata-disclosure";
import { toTargetLineageMetadataSummary } from "@/entities/nodes/object/ui/metadata/target-lineage-metadata-summary";

export type TargetObjectLineageMetadataState =
  | { status: "pending" }
  | { status: "error"; message: string }
  | { status: "loaded"; lineage: LineageMetadata };

interface TargetObjectLineageMetadataProps {
  state: TargetObjectLineageMetadataState;
}

/** The owners and the sources that a profile or an object template gives to each of its nodes. */
export function TargetObjectLineageMetadata({ state }: TargetObjectLineageMetadataProps) {
  if (state.status === "pending") {
    return (
      <TargetObjectLineageMetadataFrame>
        <Skeleton
          role="status"
          aria-label="Loading what target objects are given"
          className="h-7 w-64"
        />
      </TargetObjectLineageMetadataFrame>
    );
  }

  if (state.status === "error") {
    return (
      <TargetObjectLineageMetadataFrame>
        <p role="alert" className="py-1.5 text-danger text-xs">
          Cannot load the owners and sources given to target objects: {state.message}
        </p>
      </TargetObjectLineageMetadataFrame>
    );
  }

  const lineage = toTargetLineageMetadataSummary(state.lineage);
  if (!lineage) return null;

  return (
    <TargetObjectLineageMetadataFrame>
      <TargetLineageMetadataDisclosure
        label={<span className="mr-1.5 font-medium text-foreground">Target object</span>}
        lineage={lineage}
        inheritedOwnersText="Inherited: each target object keeps its own"
      />
    </TargetObjectLineageMetadataFrame>
  );
}

function TargetObjectLineageMetadataFrame({ children }: { children: React.ReactNode }) {
  return <div className="border-b px-3 py-2.5">{children}</div>;
}
