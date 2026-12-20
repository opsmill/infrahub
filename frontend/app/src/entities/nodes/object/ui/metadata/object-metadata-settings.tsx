import { Row } from "@/shared/components/container";
import { useFormFieldLabelEnd } from "@/shared/components/form/form-field-label-end";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import { useObjectMetadata } from "@/entities/nodes/object/ui/metadata/use-metadata";

interface ObjectMetadataSettingsProps {
  label: string;
  ownership: Ownership | null;
  canSaveMetadata: boolean;
}

export function ObjectMetadataSettings({
  label,
  ownership,
  canSaveMetadata,
}: ObjectMetadataSettingsProps) {
  const { metadata, setMetadata, changes } = useObjectMetadata();

  return (
    <MetadataDisclosure
      testId="object-metadata"
      label={label}
      metadata={metadata}
      onMetadataChange={setMetadata}
      changes={changes}
      ownership={ownership}
      canSaveMetadata={canSaveMetadata}
    >
      <ObjectMetadataTitle label={label} />
    </MetadataDisclosure>
  );
}

function ObjectMetadataTitle({ label }: { label: string }) {
  const labelEnd = useFormFieldLabelEnd();

  return (
    <Row className="min-h-4 items-start gap-1">
      <span className="min-w-0 text-pretty font-medium text-foreground text-sm">{label}</span>
      {labelEnd}
    </Row>
  );
}
