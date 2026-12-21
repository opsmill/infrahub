import { FormFieldLabelLine } from "@/shared/components/form/form-field-label-line";

import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import type { MetadataGroupContent } from "@/entities/nodes/object/ui/metadata/metadata-group";

interface ObjectMetadataDisclosureProps {
  name: string;
  testId: string;
  label: string;
  content: MetadataGroupContent | undefined;
  disabledReason?: string;
}

export function ObjectMetadataDisclosure({
  name,
  testId,
  label,
  content,
  disabledReason,
}: ObjectMetadataDisclosureProps) {
  return (
    <MetadataDisclosure
      testId={testId}
      label={label}
      groups={content ? [{ id: name, ...content }] : []}
      disabledReason={disabledReason}
    >
      <FormFieldLabelLine
        title={
          <span className="min-w-0 text-pretty font-medium text-foreground text-sm">{label}</span>
        }
      />
    </MetadataDisclosure>
  );
}
