import { FormFieldLabelLine } from "@/shared/components/form/form-field-label-line";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import { useObjectMetadata } from "@/entities/nodes/object/ui/metadata/use-metadata";

interface ObjectMetadataSettingsProps {
  label: string;
  ownership: Ownership | null;
  disabledReason?: string;
}

export function ObjectMetadataSettings({
  label,
  ownership,
  disabledReason,
}: ObjectMetadataSettingsProps) {
  const { metadata, setMetadata, changes } = useObjectMetadata();

  return (
    <MetadataDisclosure
      testId="object-metadata"
      label={label}
      metadata={metadata}
      onMetadataChange={setMetadata}
      changes={changes}
      ownership={ownership}
      disabledReason={disabledReason}
    >
      <FormFieldLabelLine
        title={
          <span className="min-w-0 text-pretty font-medium text-foreground text-sm">{label}</span>
        }
      />
    </MetadataDisclosure>
  );
}
