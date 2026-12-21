import type React from "react";

import type { MetadataSummary } from "@/entities/nodes/object/ui/metadata/metadata-summary";

export interface MetadataGroup extends MetadataSummary {
  id: string;
  labelPrefix?: string;
  isGivenToObjects?: boolean;
  inputs: React.ReactNode;
}
