import React from "react";

import type { MetadataGroup } from "@/entities/nodes/object/ui/metadata/metadata-group";

export interface MetadataDisclosureValue {
  descriptionId: string;
  label: string;
  groups: Array<MetadataGroup>;
  disabledReason?: string;
}

export const MetadataDisclosureContext = React.createContext<MetadataDisclosureValue | null>(null);

export function useMetadataDisclosure() {
  const value = React.use(MetadataDisclosureContext);
  if (!value) throw new Error("A metadata trigger must be inside a MetadataDisclosure");
  return value;
}
