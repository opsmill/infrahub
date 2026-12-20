import { FormFieldLabelLine } from "@/shared/components/form/form-field-label-line";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import type { MetadataChoices } from "@/entities/nodes/object/ui/metadata/metadata-choices";
import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import { useObjectMetadata } from "@/entities/nodes/object/ui/metadata/use-metadata";

interface ObjectMetadataSettingsProps {
  name: string;
  testId: string;
  label: string;
  ownership: Ownership | null;
  metadataChoices: MetadataChoices;
  disabledReason?: string;
}

export function ObjectMetadataSettings({
  name,
  testId,
  label,
  ownership,
  metadataChoices,
  disabledReason,
}: ObjectMetadataSettingsProps) {
  const { metadata, setMetadata, changes } = useObjectMetadata(name);

  return (
    <MetadataDisclosure
      testId={testId}
      label={label}
      metadata={metadata}
      onMetadataChange={setMetadata}
      changes={changes}
      ownership={ownership}
      metadataChoices={metadataChoices}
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
