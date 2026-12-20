import type React from "react";

import { Skeleton } from "@/shared/components/loading/skeleton";

import type { DataLineage } from "@/entities/nodes/object/domain/model/node-metadata";
import { GivenLineageDisclosure } from "@/entities/nodes/object/ui/metadata/given-lineage-disclosure";
import { toGivenLineage } from "@/entities/nodes/object/ui/metadata/given-value";

export type TargetObjectLineageState =
  | { status: "pending" }
  | { status: "error"; message: string }
  | { status: "loaded"; lineage: DataLineage };

interface TargetObjectLineageProps {
  state: TargetObjectLineageState;
}

/** The owners and the sources that a profile or an object template gives to each of its nodes. */
export function TargetObjectLineage({ state }: TargetObjectLineageProps) {
  if (state.status === "pending") {
    return (
      <TargetObjectLineageFrame>
        <Skeleton
          role="status"
          aria-label="Loading what target objects are given"
          className="h-7 w-64"
        />
      </TargetObjectLineageFrame>
    );
  }

  if (state.status === "error") {
    return (
      <TargetObjectLineageFrame>
        <p role="alert" className="py-1.5 text-danger text-xs">
          Cannot load the owners and sources given to target objects: {state.message}
        </p>
      </TargetObjectLineageFrame>
    );
  }

  const lineage = toGivenLineage(state.lineage);
  if (!lineage) return null;

  return (
    <TargetObjectLineageFrame>
      <GivenLineageDisclosure
        label={<span className="mr-1.5 font-medium text-foreground">Target object</span>}
        lineage={lineage}
        inheritedOwnersText="Inherited: each target object keeps its own"
      />
    </TargetObjectLineageFrame>
  );
}

function TargetObjectLineageFrame({ children }: { children: React.ReactNode }) {
  return <div className="border-b px-3 py-2.5">{children}</div>;
}
