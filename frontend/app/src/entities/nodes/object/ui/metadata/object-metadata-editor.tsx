import type { LineageMetadataChoices } from "@/shared/components/form/type";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import { LineageMetadataInputs } from "@/entities/nodes/object/ui/metadata/lineage-metadata-inputs";
import { lineageMetadataSummary } from "@/entities/nodes/object/ui/metadata/lineage-metadata-summary";
import { ObjectMetadataDisclosure } from "@/entities/nodes/object/ui/metadata/object-metadata-disclosure";
import { useObjectLineageMetadata } from "@/entities/nodes/object/ui/metadata/use-lineage-metadata";

interface ObjectMetadataEditorProps {
  name: string;
  testId: string;
  label: string;
  ownership: Ownership | null;
  lineageMetadataChoices: LineageMetadataChoices;
  disabledReason?: string;
}

export function ObjectMetadataEditor({
  name,
  testId,
  label,
  ownership,
  lineageMetadataChoices,
  disabledReason,
}: ObjectMetadataEditorProps) {
  const { metadata, setMetadata, changes } = useObjectLineageMetadata(name);

  return (
    <ObjectMetadataDisclosure
      name={name}
      testId={testId}
      label={label}
      content={{
        ...lineageMetadataSummary({ metadata, ownership, lineageMetadataChoices, changes }),
        inputs: metadata && (
          <LineageMetadataInputs
            variant="row"
            value={metadata}
            onChange={setMetadata}
            lineageMetadataChoices={lineageMetadataChoices}
          />
        ),
      }}
      disabledReason={disabledReason}
    />
  );
}
