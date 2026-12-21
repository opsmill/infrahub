import type React from "react";

import type {
  FieldMetadataGroupId,
  FormFieldMetadataSettings,
} from "@/shared/components/form/type";

import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import type { MetadataGroup } from "@/entities/nodes/object/ui/metadata/metadata-group";
import { useFieldMetadata } from "@/entities/nodes/object/ui/metadata/use-metadata";

const GROUP_ORDER: Array<FieldMetadataGroupId> = ["own", "target"];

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

  const groups = GROUP_ORDER.flatMap((id): Array<MetadataGroup> => {
    const groupSettings = settings[id];
    if (!groupSettings) return [];

    return [
      {
        id,
        labelPrefix: groupSettings.labelPrefix,
        isGivenToObjects: id === "target",
        metadata: metadata?.[id],
        onMetadataChange: (nextMetadata) => setMetadata(id, nextMetadata),
        changes: changesOf(id),
        ownership: groupSettings.ownership,
        metadataChoices: groupSettings.metadataChoices,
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
