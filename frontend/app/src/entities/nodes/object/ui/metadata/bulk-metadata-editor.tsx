import type React from "react";
import * as R from "remeda";

import type {
  FormFieldLineageMetadataSettings,
  LineageMetadataChoices,
  LineageMetadataScope,
} from "@/shared/components/form/type";

import { FieldMetadataDisclosure } from "@/entities/nodes/object/ui/metadata/field-metadata-disclosure";
import { BulkLineageMetadataInputs } from "@/entities/nodes/object/ui/metadata/lineage-metadata-inputs";
import { bulkLineageMetadataSummary } from "@/entities/nodes/object/ui/metadata/lineage-metadata-summary";
import { ObjectMetadataDisclosure } from "@/entities/nodes/object/ui/metadata/object-metadata-disclosure";
import {
  useBulkFieldLineageMetadata,
  useBulkObjectLineageMetadata,
} from "@/entities/nodes/object/ui/metadata/use-lineage-metadata";

interface BulkFieldMetadataEditorProps {
  fieldName: string;
  fieldLabel: string;
  lineageMetadataSettings: FormFieldLineageMetadataSettings;
  children: React.ReactNode;
}

export function BulkFieldMetadataEditor({
  fieldName,
  fieldLabel,
  lineageMetadataSettings,
  children,
}: BulkFieldMetadataEditorProps) {
  const { metadata, setMetadata } = useBulkFieldLineageMetadata(fieldName);

  const contents = R.mapValues(lineageMetadataSettings, (scopeSettings, key) => {
    const id = key as LineageMetadataScope;
    const scopeLineageMetadata = metadata?.[id];
    if (!scopeLineageMetadata) return;

    return {
      ...bulkLineageMetadataSummary({
        metadata: scopeLineageMetadata,
        lineageMetadataChoices: scopeSettings.lineageMetadataChoices,
      }),
      inputs: (
        <BulkLineageMetadataInputs
          value={scopeLineageMetadata}
          onChange={(nextMetadata) => setMetadata(id, nextMetadata)}
          lineageMetadataChoices={scopeSettings.lineageMetadataChoices}
          labelPrefix={scopeSettings.labelPrefix}
        />
      ),
    };
  });

  return (
    <FieldMetadataDisclosure
      fieldName={fieldName}
      fieldLabel={fieldLabel}
      lineageMetadataSettings={lineageMetadataSettings}
      contents={contents}
    >
      {children}
    </FieldMetadataDisclosure>
  );
}

interface BulkObjectMetadataEditorProps {
  name: string;
  testId: string;
  label: string;
  lineageMetadataChoices: LineageMetadataChoices;
}

export function BulkObjectMetadataEditor({
  name,
  testId,
  label,
  lineageMetadataChoices,
}: BulkObjectMetadataEditorProps) {
  const { metadata, setMetadata } = useBulkObjectLineageMetadata(name);

  return (
    <ObjectMetadataDisclosure
      name={name}
      testId={testId}
      label={label}
      content={
        metadata && {
          ...bulkLineageMetadataSummary({ metadata, lineageMetadataChoices }),
          inputs: (
            <BulkLineageMetadataInputs
              value={metadata}
              onChange={setMetadata}
              lineageMetadataChoices={lineageMetadataChoices}
            />
          ),
        }
      }
    />
  );
}
