import { ObjectMetadataButton } from "@/entities/nodes/object/ui/metadata/metadata-chip";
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
      label={label}
      groups={content ? [{ id: name, ...content }] : []}
      disabledReason={disabledReason}
    >
      <ObjectMetadataButton testId={testId} />
    </MetadataDisclosure>
  );
}
