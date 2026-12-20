import type React from "react";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import type { MetadataChoices } from "@/entities/nodes/object/ui/metadata/metadata-choices";
import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import { useFieldMetadata } from "@/entities/nodes/object/ui/metadata/use-metadata";

interface FieldMetadataSettingsProps {
  fieldName: string;
  fieldLabel: string;
  ownership: Ownership | null;
  metadataChoices: MetadataChoices;
  disabledReason?: string;
  children: React.ReactNode;
}

export function FieldMetadataSettings({
  fieldName,
  fieldLabel,
  ownership,
  metadataChoices,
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
      metadataChoices={metadataChoices}
      disabledReason={disabledReason}
    >
      {children}
    </MetadataDisclosure>
  );
}
