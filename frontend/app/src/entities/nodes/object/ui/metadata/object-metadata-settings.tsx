import { FormFieldLabelLine } from "@/shared/components/form/form-field-label-line";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import type { OwnerChoices } from "@/entities/nodes/object/ui/metadata/owner-choices";
import { useObjectMetadata } from "@/entities/nodes/object/ui/metadata/use-metadata";

interface ObjectMetadataSettingsProps {
  name: string;
  testId: string;
  label: string;
  ownership: Ownership | null;
  ownerChoices: OwnerChoices;
  disabledReason?: string;
}

export function ObjectMetadataSettings({
  name,
  testId,
  label,
  ownership,
  ownerChoices,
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
      ownerChoices={ownerChoices}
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
