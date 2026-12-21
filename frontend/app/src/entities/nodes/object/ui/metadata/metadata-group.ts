import type React from "react";

import type { MetadataSummary } from "@/entities/nodes/object/ui/metadata/metadata-summary";

export interface MetadataGroupContent extends MetadataSummary {
  inputs: React.ReactNode;
}

export interface MetadataGroup extends MetadataGroupContent {
  id: string;
  labelPrefix?: string;
  isGivenToObjects?: boolean;
}
