import type React from "react";

import type { LineageMetadataSummary } from "@/entities/nodes/object/ui/metadata/lineage-metadata-summary";

export interface MetadataDisclosureScopeContent extends LineageMetadataSummary {
  inputs: React.ReactNode;
}

export interface MetadataDisclosureScope extends MetadataDisclosureScopeContent {
  id: string;
  labelPrefix?: string;
  isTarget?: boolean;
}
