import type { FormMetadataValue } from "@/shared/components/form/type";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import type { MetadataChoices } from "@/entities/nodes/object/ui/metadata/metadata-choices";
import type { MetadataChanges } from "@/entities/nodes/object/ui/metadata/use-metadata";

export interface MetadataGroup {
  id: string;
  name?: string;
  /** Marks what a profile or template gives, which a chip shows apart from the field's own metadata. */
  isGiven?: boolean;
  metadata: FormMetadataValue | undefined;
  onMetadataChange: (metadata: FormMetadataValue) => void;
  changes: MetadataChanges;
  ownership: Ownership | null;
  metadataChoices: MetadataChoices;
}
