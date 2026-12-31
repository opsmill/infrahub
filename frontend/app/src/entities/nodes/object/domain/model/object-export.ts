import { IP_ADDRESS_GENERIC } from "@/entities/ipam/ip-addresses/domain/model/ip-address";
import { IP_PREFIX_GENERIC } from "@/entities/ipam/ip-prefixes/domain/model/ip-prefix";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";

export const EXPORT_NODE_LIMIT = 10_000;

// The GraphQL resolver of these two kinds returns no node metadata.
export const KINDS_WITHOUT_NODE_METADATA: ReadonlyArray<string> = [
  IP_PREFIX_GENERIC,
  IP_ADDRESS_GENERIC,
];

export const CSV_SEPARATORS = [",", ";"] as const;

export type CsvSeparator = (typeof CSV_SEPARATORS)[number];

export const DEFAULT_CSV_SEPARATOR: CsvSeparator = ",";

export const EXPORT_CORE_COLUMNS = ["id", "hfid", "display_label", "kind"] as const;

export const EXPORT_METADATA_COLUMNS = [
  "created_at",
  "updated_at",
  "created_by",
  "updated_by",
] as const;

// These kinds hold secrets or structured values that do not fit in one text cell.
export const NON_EXPORTABLE_ATTRIBUTE_KINDS: ReadonlySet<string> = new Set([
  ATTRIBUTE_KIND.PASSWORD,
  ATTRIBUTE_KIND.HASHED_PASSWORD,
  ATTRIBUTE_KIND.JSON,
  ATTRIBUTE_KIND.LIST,
  ATTRIBUTE_KIND.ANY,
]);

export const EXPORT_TIME_ZONE = "UTC";

export type ExportColumn = {
  name: string;
  source: "core" | "attribute" | "relationship" | "metadata";
  attributeKind?: string;
  cardinality?: "one" | "many";
};

export const isCsvSeparator = (value: unknown): value is CsvSeparator =>
  CSV_SEPARATORS.some((separator) => separator === value);
