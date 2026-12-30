import { ObjectMetadataButton } from "@/entities/nodes/object/ui/metadata/metadata-button";
import { MetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure";
import type { MetadataDisclosureScopeContent } from "@/entities/nodes/object/ui/metadata/metadata-disclosure-scope";

interface ObjectMetadataDisclosureProps {
  name: string;
  testId: string;
  label: string;
  content: MetadataDisclosureScopeContent | undefined;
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
      scopes={content ? [{ id: name, ...content }] : []}
      disabledReason={disabledReason}
    >
      <ObjectMetadataButton testId={testId} />
    </MetadataDisclosure>
  );
}
