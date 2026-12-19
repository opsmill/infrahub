import React from "react";
import { useWatch } from "react-hook-form";

import type { FormMetadataValue } from "@/shared/components/form/type";

export const metadataPathOf = (fieldName: string) => `${fieldName}.metadata`;

export function isMetadataSet(metadata: FormMetadataValue | undefined): boolean {
  if (!metadata) return false;
  const sourceCount = metadata.sources.nodes.length + metadata.sources.deletedIds.length;
  return metadata.owners.status !== "not-set" || sourceCount > 0;
}

export function useIsMetadataSet(fieldName: string): boolean {
  const metadata: FormMetadataValue | undefined = useWatch({ name: metadataPathOf(fieldName) });
  return isMetadataSet(metadata);
}

export function useMetadataDisclosure(metadata: FormMetadataValue | undefined) {
  const isLocked = isMetadataSet(metadata);
  const [isExpandedByUser, setIsExpandedByUser] = React.useState(isLocked);

  return {
    isExpanded: isExpandedByUser || isLocked,
    onExpandedChange: (isExpanded: boolean) => {
      if (!isLocked) setIsExpandedByUser(isExpanded);
    },
  };
}
