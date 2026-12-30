import type React from "react";
import * as R from "remeda";

import type {
  FormFieldLineageMetadataSettings,
  LineageMetadataScope,
} from "@/shared/components/form/type";

import { FieldMetadataDisclosure } from "@/entities/nodes/object/ui/metadata/field-metadata-disclosure";
import { LineageMetadataInputs } from "@/entities/nodes/object/ui/metadata/lineage-metadata-inputs";
import { lineageMetadataSummary } from "@/entities/nodes/object/ui/metadata/lineage-metadata-summary";
import { useFieldLineageMetadata } from "@/entities/nodes/object/ui/metadata/use-lineage-metadata";

interface FieldMetadataEditorProps {
  fieldName: string;
  fieldLabel: string;
  lineageMetadataSettings: FormFieldLineageMetadataSettings;
  disabledReason?: string;
  children: React.ReactNode;
}

export function FieldMetadataEditor({
  fieldName,
  fieldLabel,
  lineageMetadataSettings,
  disabledReason,
  children,
}: FieldMetadataEditorProps) {
  const { metadata, setMetadata, changesOf } = useFieldLineageMetadata(fieldName);

  const contents = R.mapValues(lineageMetadataSettings, (scopeSettings, key) => {
    const id = key as LineageMetadataScope;
    const scopeLineageMetadata = metadata?.[id];
    return {
      ...lineageMetadataSummary({
        metadata: scopeLineageMetadata,
        ownership: scopeSettings.ownership,
        lineageMetadataChoices: scopeSettings.lineageMetadataChoices,
        changes: changesOf(id),
      }),
      inputs: scopeLineageMetadata && (
        <LineageMetadataInputs
          variant="row"
          value={scopeLineageMetadata}
          onChange={(nextMetadata) => setMetadata(id, nextMetadata)}
          lineageMetadataChoices={scopeSettings.lineageMetadataChoices}
          metadataPermissions={scopeSettings.metadataPermissions}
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
      disabledReason={disabledReason}
    >
      {children}
    </FieldMetadataDisclosure>
  );
}
