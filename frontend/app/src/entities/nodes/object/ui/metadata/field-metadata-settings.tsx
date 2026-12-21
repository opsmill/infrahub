import type React from "react";
import * as R from "remeda";

import type {
  FieldMetadataGroupId,
  FormFieldMetadataSettings,
} from "@/shared/components/form/type";

import { FieldMetadataDisclosure } from "@/entities/nodes/object/ui/metadata/field-metadata-disclosure";
import { MetadataFields } from "@/entities/nodes/object/ui/metadata/metadata-fields";
import { metadataSummary } from "@/entities/nodes/object/ui/metadata/metadata-summary";
import { useFieldMetadata } from "@/entities/nodes/object/ui/metadata/use-metadata";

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

  const contents = R.mapValues(settings, (groupSettings, key) => {
    const id = key as FieldMetadataGroupId;
    const groupMetadata = metadata?.[id];
    return {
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
    };
  });

  return (
    <FieldMetadataDisclosure
      fieldName={fieldName}
      fieldLabel={fieldLabel}
      settings={settings}
      contents={contents}
      disabledReason={disabledReason}
    >
      {children}
    </FieldMetadataDisclosure>
  );
}
