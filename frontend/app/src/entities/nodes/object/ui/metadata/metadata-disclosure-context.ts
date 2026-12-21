import React from "react";

import type { MetadataDisclosureScope } from "@/entities/nodes/object/ui/metadata/metadata-disclosure-scope";

export interface MetadataDisclosureValue {
  descriptionId: string;
  label: string;
  scopes: Array<MetadataDisclosureScope>;
  disabledReason?: string;
}

export const MetadataDisclosureContext = React.createContext<MetadataDisclosureValue | null>(null);

export function useMetadataDisclosure() {
  const value = React.use(MetadataDisclosureContext);
  if (!value) throw new Error("A metadata trigger must be inside a MetadataDisclosure");
  return value;
}
