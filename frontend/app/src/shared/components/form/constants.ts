import type { EmptyFieldValue, FormBulkLineageMetadataValue } from "@/shared/components/form/type";

export const DEFAULT_FORM_FIELD_VALUE: EmptyFieldValue = {
  source: null,
  value: null,
};

export const RELATIONSHIP_BULK_ADD_PREFIX = "__add_";
export const RELATIONSHIP_BULK_REMOVE_PREFIX = "__remove_";

export const OBJECT_LINEAGE_METADATA_FIELD = "node_metadata";
export const TARGET_LINEAGE_METADATA_FIELD = "__target_lineage_metadata";
export const BULK_LINEAGE_METADATA_FIELD = "__bulk_lineage_metadata";

export const UNCHANGED_BULK_LINEAGE_METADATA: FormBulkLineageMetadataValue = {
  owners: { operation: "leave-unchanged" },
  sources: { operation: "leave-unchanged" },
};
export const BULK_OBJECT_LINEAGE_METADATA_FIELD = `${BULK_LINEAGE_METADATA_FIELD}.object`;
export const BULK_TARGET_LINEAGE_METADATA_FIELD = `${BULK_LINEAGE_METADATA_FIELD}.target`;
