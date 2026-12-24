import type { OwnershipOrigin } from "@/entities/nodes/object/domain/model/node-metadata";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";

export function InheritedFrom({ origin }: { origin: OwnershipOrigin }) {
  switch (origin.from) {
    case "self":
      return null;
    case "object":
      return "From the object";
    default:
      if (!origin.node) return `From a deleted ${origin.from}`;
      if (origin.from === "parent") return `From parent ${getNodeLabel(origin.node)}`;
      return `From ${getNodeLabel(origin.node)}`;
  }
}
