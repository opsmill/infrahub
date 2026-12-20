import type { FormMetadataValue, MetadataChoices } from "@/shared/components/form/type";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import type { MetadataChanges } from "@/entities/nodes/object/ui/metadata/use-metadata";

export interface MetadataGroup {
  id: string;
  labelPrefix?: string;
  isGivenToObjects?: boolean;
  metadata: FormMetadataValue | undefined;
  onMetadataChange: (metadata: FormMetadataValue) => void;
  changes: MetadataChanges;
  ownership: Ownership | null;
  metadataChoices: MetadataChoices;
}
