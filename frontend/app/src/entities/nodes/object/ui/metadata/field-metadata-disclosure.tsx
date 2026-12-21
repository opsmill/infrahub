import type React from "react";

import { FormFieldLabelEndProvider } from "@/shared/components/form/form-field-label-end";
import type {
  FormFieldLineageMetadataSettings,
  LineageMetadataScope,
} from "@/shared/components/form/type";

import { FieldMetadataButton } from "@/entities/nodes/object/ui/metadata/metadata-button";
import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import type {
  MetadataDisclosureScope,
  MetadataDisclosureScopeContent,
} from "@/entities/nodes/object/ui/metadata/metadata-disclosure-scope";

const LINEAGE_METADATA_SCOPE_ORDER: Array<LineageMetadataScope> = ["own", "target"];

export type FieldMetadataDisclosureScopeContents = Partial<
  Record<LineageMetadataScope, MetadataDisclosureScopeContent | undefined>
>;

interface FieldMetadataDisclosureProps {
  fieldName: string;
  fieldLabel: string;
  lineageMetadataSettings: FormFieldLineageMetadataSettings;
  contents: FieldMetadataDisclosureScopeContents;
  disabledReason?: string;
  children: React.ReactNode;
}

export function FieldMetadataDisclosure({
  fieldName,
  fieldLabel,
  lineageMetadataSettings,
  contents,
  disabledReason,
  children,
}: FieldMetadataDisclosureProps) {
  const scopes = LINEAGE_METADATA_SCOPE_ORDER.flatMap((id): Array<MetadataDisclosureScope> => {
    const scopeSettings = lineageMetadataSettings[id];
    const content = contents[id];
    if (!scopeSettings || !content) return [];

    return [
      {
        id,
        labelPrefix: scopeSettings.labelPrefix,
        isTarget: id === "target",
        ...content,
      },
    ];
  });

  return (
    <MetadataDisclosure label={fieldLabel} scopes={scopes} disabledReason={disabledReason}>
      <FormFieldLabelEndProvider
        end={<FieldMetadataButton testId={`field-metadata-${fieldName}`} />}
      >
        {children}
      </FormFieldLabelEndProvider>
    </MetadataDisclosure>
  );
}
