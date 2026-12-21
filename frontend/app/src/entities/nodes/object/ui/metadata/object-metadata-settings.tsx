import { FormFieldLabelLine } from "@/shared/components/form/form-field-label-line";
import type { MetadataChoices } from "@/shared/components/form/type";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import { MetadataFields } from "@/entities/nodes/object/ui/metadata/metadata-fields";
import { metadataSummary } from "@/entities/nodes/object/ui/metadata/metadata-summary";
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
      groups={[
        {
          id: name,
          ...metadataSummary({ metadata, ownership, metadataChoices, changes }),
          inputs: metadata && (
            <MetadataFields
              variant="row"
              value={metadata}
              onChange={setMetadata}
              metadataChoices={metadataChoices}
            />
          ),
        },
      ]}
      disabledReason={disabledReason}
    >
      <ObjectMetadataLabel label={label} />
    </MetadataDisclosure>
  );
}

export function ObjectMetadataLabel({ label }: { label: string }) {
  return (
    <FormFieldLabelLine
      title={
        <span className="min-w-0 text-pretty font-medium text-foreground text-sm">{label}</span>
      }
    />
  );
}
