import type React from "react";

import type { FormFieldMetadataSettings, MetadataChoices } from "@/shared/components/form/type";

import { FIELD_METADATA_GROUP_ORDER } from "@/entities/nodes/object/ui/metadata/field-metadata-settings";
import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import { BulkMetadataFields } from "@/entities/nodes/object/ui/metadata/metadata-fields";
import type { MetadataGroup } from "@/entities/nodes/object/ui/metadata/metadata-group";
import { bulkMetadataSummary } from "@/entities/nodes/object/ui/metadata/metadata-summary";
import { ObjectMetadataLabel } from "@/entities/nodes/object/ui/metadata/object-metadata-settings";
import {
  useBulkFieldMetadata,
  useBulkObjectMetadata,
} from "@/entities/nodes/object/ui/metadata/use-metadata";

interface BulkFieldMetadataSettingsProps {
  fieldName: string;
  fieldLabel: string;
  settings: FormFieldMetadataSettings;
  children: React.ReactNode;
}

export function BulkFieldMetadataSettings({
  fieldName,
  fieldLabel,
  settings,
  children,
}: BulkFieldMetadataSettingsProps) {
  const { metadata, setMetadata } = useBulkFieldMetadata(fieldName);

  const groups = FIELD_METADATA_GROUP_ORDER.flatMap((id): Array<MetadataGroup> => {
    const groupSettings = settings[id];
    const groupMetadata = metadata?.[id];
    if (!groupSettings || !groupMetadata) return [];

    return [
      {
        id,
        labelPrefix: groupSettings.labelPrefix,
        isGivenToObjects: id === "target",
        ...bulkMetadataSummary({
          metadata: groupMetadata,
          metadataChoices: groupSettings.metadataChoices,
        }),
        inputs: (
          <BulkMetadataFields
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
    <MetadataDisclosure testId={`field-metadata-${fieldName}`} label={fieldLabel} groups={groups}>
      {children}
    </MetadataDisclosure>
  );
}

interface BulkObjectMetadataSettingsProps {
  name: string;
  testId: string;
  label: string;
  metadataChoices: MetadataChoices;
}

export function BulkObjectMetadataSettings({
  name,
  testId,
  label,
  metadataChoices,
}: BulkObjectMetadataSettingsProps) {
  const { metadata, setMetadata } = useBulkObjectMetadata(name);
  const groups: Array<MetadataGroup> = metadata
    ? [
        {
          id: name,
          ...bulkMetadataSummary({ metadata, metadataChoices }),
          inputs: (
            <BulkMetadataFields
              value={metadata}
              onChange={setMetadata}
              metadataChoices={metadataChoices}
            />
          ),
        },
      ]
    : [];

  return (
    <MetadataDisclosure testId={testId} label={label} groups={groups}>
      <ObjectMetadataLabel label={label} />
    </MetadataDisclosure>
  );
}
