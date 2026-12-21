import type { EmptyFieldValue, FormBulkMetadataValue } from "@/shared/components/form/type";

export const DEFAULT_FORM_FIELD_VALUE: EmptyFieldValue = {
  source: null,
  value: null,
};

export const RELATIONSHIP_BULK_ADD_PREFIX = "__add_";
export const RELATIONSHIP_BULK_REMOVE_PREFIX = "__remove_";

export const OBJECT_METADATA_FIELD = "node_metadata";
export const TARGET_METADATA_FIELD = "__target_metadata";
export const BULK_METADATA_FIELD = "__bulk_metadata";

export const UNCHANGED_BULK_METADATA: FormBulkMetadataValue = {
  owners: { operation: "leave-unchanged" },
  sources: { operation: "leave-unchanged" },
};
export const BULK_OBJECT_METADATA_FIELD = `${BULK_METADATA_FIELD}.object`;
export const BULK_TARGET_METADATA_FIELD = `${BULK_METADATA_FIELD}.target`;
