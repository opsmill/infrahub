import type { FormLineageMetadataSettings } from "@/shared/components/form/type";

const METADATA_LABEL = "Metadata";

export function objectMetadataLabel({ labelPrefix }: FormLineageMetadataSettings) {
  return labelPrefix ? `${labelPrefix} ${METADATA_LABEL.toLowerCase()}` : METADATA_LABEL;
}
