import type React from "react";

import { FormFieldLabelEndProvider } from "@/shared/components/form/form-field-label-end";
import type {
  FieldMetadataGroupId,
  FormFieldMetadataSettings,
} from "@/shared/components/form/type";

import { MetadataChip } from "@/entities/nodes/object/ui/metadata/metadata-chip";
import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import type {
  MetadataGroup,
  MetadataGroupContent,
} from "@/entities/nodes/object/ui/metadata/metadata-group";

const FIELD_METADATA_GROUP_ORDER: Array<FieldMetadataGroupId> = ["own", "target"];

export type FieldMetadataGroupContents = Partial<
  Record<FieldMetadataGroupId, MetadataGroupContent | undefined>
>;

interface FieldMetadataDisclosureProps {
  fieldName: string;
  fieldLabel: string;
  settings: FormFieldMetadataSettings;
  contents: FieldMetadataGroupContents;
  disabledReason?: string;
  children: React.ReactNode;
}

export function FieldMetadataDisclosure({
  fieldName,
  fieldLabel,
  settings,
  contents,
  disabledReason,
  children,
}: FieldMetadataDisclosureProps) {
  const groups = FIELD_METADATA_GROUP_ORDER.flatMap((id): Array<MetadataGroup> => {
    const groupSettings = settings[id];
    const content = contents[id];
    if (!groupSettings || !content) return [];

    return [
      {
        id,
        labelPrefix: groupSettings.labelPrefix,
        isGivenToObjects: id === "target",
        ...content,
      },
    ];
  });

  return (
    <MetadataDisclosure label={fieldLabel} groups={groups} disabledReason={disabledReason}>
      <FormFieldLabelEndProvider end={<MetadataChip testId={`field-metadata-${fieldName}`} />}>
        {children}
      </FormFieldLabelEndProvider>
    </MetadataDisclosure>
  );
}
