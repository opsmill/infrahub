import type { MetadataChoices } from "@/shared/components/form/type";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import { MetadataFields } from "@/entities/nodes/object/ui/metadata/metadata-fields";
import { metadataSummary } from "@/entities/nodes/object/ui/metadata/metadata-summary";
import { ObjectMetadataDisclosure } from "@/entities/nodes/object/ui/metadata/object-metadata-disclosure";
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
    <ObjectMetadataDisclosure
      name={name}
      testId={testId}
      label={label}
      content={{
        ...metadataSummary({ metadata, ownership, metadataChoices, changes }),
        inputs: metadata && (
          <MetadataFields
            variant="row"
            value={metadata}
            onChange={setMetadata}
            metadataChoices={metadataChoices}
          />
        ),
      }}
      disabledReason={disabledReason}
    />
  );
}
