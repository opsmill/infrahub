import type { EmptyFieldValue } from "@/shared/components/form/type";

export const DEFAULT_FORM_FIELD_VALUE: EmptyFieldValue = {
  source: null,
  value: null,
};

export const RELATIONSHIP_BULK_ADD_PREFIX = "__add_";
export const RELATIONSHIP_BULK_REMOVE_PREFIX = "__remove_";

export const OBJECT_METADATA_FIELD = "node_metadata";
export const TARGET_METADATA_FIELD = "__target_metadata";
