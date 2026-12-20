import type React from "react";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import type { OwnerChoices } from "@/entities/nodes/object/ui/metadata/owner-choices";
import { useFieldMetadata } from "@/entities/nodes/object/ui/metadata/use-metadata";

interface FieldMetadataSettingsProps {
  fieldName: string;
  fieldLabel: string;
  ownership: Ownership | null;
  ownerChoices: OwnerChoices;
  disabledReason?: string;
  children: React.ReactNode;
}

export function FieldMetadataSettings({
  fieldName,
  fieldLabel,
  ownership,
  ownerChoices,
  disabledReason,
  children,
}: FieldMetadataSettingsProps) {
  const { metadata, setMetadata, changes } = useFieldMetadata(fieldName);

  return (
    <MetadataDisclosure
      testId={`field-metadata-${fieldName}`}
      label={fieldLabel}
      metadata={metadata}
      onMetadataChange={setMetadata}
      changes={changes}
      ownership={ownership}
      ownerChoices={ownerChoices}
      disabledReason={disabledReason}
    >
      {children}
    </MetadataDisclosure>
  );
}
