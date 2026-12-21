import type React from "react";

import type {
  FieldMetadataGroupId,
  FormFieldMetadataSettings,
} from "@/shared/components/form/type";

import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import { MetadataFields } from "@/entities/nodes/object/ui/metadata/metadata-fields";
import type { MetadataGroup } from "@/entities/nodes/object/ui/metadata/metadata-group";
import { metadataSummary } from "@/entities/nodes/object/ui/metadata/metadata-summary";
import { useFieldMetadata } from "@/entities/nodes/object/ui/metadata/use-metadata";

export const FIELD_METADATA_GROUP_ORDER: Array<FieldMetadataGroupId> = ["own", "target"];

interface FieldMetadataSettingsProps {
  fieldName: string;
  fieldLabel: string;
  settings: FormFieldMetadataSettings;
  disabledReason?: string;
  children: React.ReactNode;
}

export function FieldMetadataSettings({
  fieldName,
  fieldLabel,
  settings,
  disabledReason,
  children,
}: FieldMetadataSettingsProps) {
  const { metadata, setMetadata, changesOf } = useFieldMetadata(fieldName);

  const groups = FIELD_METADATA_GROUP_ORDER.flatMap((id): Array<MetadataGroup> => {
    const groupSettings = settings[id];
    if (!groupSettings) return [];

    const groupMetadata = metadata?.[id];
    return [
      {
        id,
        labelPrefix: groupSettings.labelPrefix,
        isGivenToObjects: id === "target",
        ...metadataSummary({
          metadata: groupMetadata,
          ownership: groupSettings.ownership,
          metadataChoices: groupSettings.metadataChoices,
          changes: changesOf(id),
        }),
        inputs: groupMetadata && (
          <MetadataFields
            variant="row"
            value={groupMetadata}
            onChange={(nextMetadata) => setMetadata(id, nextMetadata)}
            metadataChoices={groupSettings.metadataChoices}
            labelPrefix={groupSettings.labelPrefix}
          />
        ),
      },
    ];
  });

  return (
    <MetadataDisclosure
      testId={`field-metadata-${fieldName}`}
      label={fieldLabel}
      groups={groups}
      disabledReason={disabledReason}
    >
      {children}
    </MetadataDisclosure>
  );
}
