import type React from "react";
import * as R from "remeda";

import type {
  FieldMetadataGroupId,
  FormFieldMetadataSettings,
  MetadataChoices,
} from "@/shared/components/form/type";

import { FieldMetadataDisclosure } from "@/entities/nodes/object/ui/metadata/field-metadata-disclosure";
import { BulkMetadataFields } from "@/entities/nodes/object/ui/metadata/metadata-fields";
import { bulkMetadataSummary } from "@/entities/nodes/object/ui/metadata/metadata-summary";
import { ObjectMetadataDisclosure } from "@/entities/nodes/object/ui/metadata/object-metadata-disclosure";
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

  const contents = R.mapValues(settings, (groupSettings, key) => {
    const id = key as FieldMetadataGroupId;
    const groupMetadata = metadata?.[id];
    if (!groupMetadata) return;

    return {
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
    };
  });

  return (
    <FieldMetadataDisclosure
      fieldName={fieldName}
      fieldLabel={fieldLabel}
      settings={settings}
      contents={contents}
    >
      {children}
    </FieldMetadataDisclosure>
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

  return (
    <ObjectMetadataDisclosure
      name={name}
      testId={testId}
      label={label}
      content={
        metadata && {
          ...bulkMetadataSummary({ metadata, metadataChoices }),
          inputs: (
            <BulkMetadataFields
              value={metadata}
              onChange={setMetadata}
              metadataChoices={metadataChoices}
            />
          ),
        }
      }
    />
  );
}
