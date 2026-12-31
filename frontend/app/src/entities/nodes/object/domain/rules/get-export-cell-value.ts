import { TZDate } from "@date-fns/tz";
import { format, isValid, parseISO } from "date-fns";

import type {
  NodeAttribute,
  NodeCore,
  NodeFields,
  NodeObject,
} from "@/entities/nodes/object/domain/model/node";
import {
  EXPORT_TIME_ZONE,
  type ExportColumn,
} from "@/entities/nodes/object/domain/model/object-export";
import { isNodeRelationshipMany } from "@/entities/nodes/object/domain/rules/is-node-relationship-many";
import { isNodeRelationshipOne } from "@/entities/nodes/object/domain/rules/is-node-relationship-one";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";

const HFID_SEPARATOR = "__";
const PEER_SEPARATOR = ", ";
const UTC_DATE_TIME_PATTERN = "yyyy-MM-dd'T'HH:mm:ss'Z'";

type EdgeMetadata = Record<string, unknown> | null | undefined;

const isNodeAttribute = (value: NodeFields[string]): value is NodeAttribute =>
  value !== null && typeof value === "object" && "value" in value;

const toText = (value: unknown): string => {
  if (value === null || value === undefined) {
    return "";
  }

  if (typeof value === "string") {
    return value;
  }

  if (typeof value === "number" || typeof value === "boolean" || typeof value === "bigint") {
    return String(value);
  }

  return JSON.stringify(value);
};

const toUtcDateTime = (value: unknown): string => {
  if (typeof value !== "string") {
    return toText(value);
  }

  const date = parseISO(value);
  if (!isValid(date)) {
    return value;
  }

  return format(new TZDate(date, EXPORT_TIME_ZONE), UTC_DATE_TIME_PATTERN);
};

const joinHfid = (hfid: NodeCore["hfid"]): string => hfid?.join(HFID_SEPARATOR) ?? "";

const getPeerValue = (peer: NodeCore): string => {
  if (peer.hfid?.length) {
    return joinHfid(peer.hfid);
  }

  return peer.display_label || peer.id;
};

const getCoreValue = (node: NodeObject, name: string): string => {
  switch (name) {
    case "id":
      return node.id;
    case "hfid":
      return joinHfid(node.hfid);
    case "display_label":
      return node.display_label ?? "";
    case "kind":
      return node.__typename;
    default:
      return "";
  }
};

const getAttributeValue = (field: NodeFields[string], attributeKind?: string): string => {
  if (!isNodeAttribute(field)) {
    return "";
  }

  if (attributeKind === ATTRIBUTE_KIND.DATETIME) {
    return toUtcDateTime(field.value);
  }

  return toText(field.value);
};

const getRelationshipValue = (field: NodeFields[string]): string => {
  if (isNodeRelationshipOne(field)) {
    return field.node ? getPeerValue(field.node) : "";
  }

  if (isNodeRelationshipMany(field)) {
    return field.edges
      .flatMap(({ node: peer }) => (peer ? [getPeerValue(peer)] : []))
      .join(PEER_SEPARATOR);
  }

  return "";
};

const getMetadataValue = (edgeMetadata: EdgeMetadata, name: string): string => {
  const value = edgeMetadata?.[name];

  switch (name) {
    case "created_at":
    case "updated_at":
      return toUtcDateTime(value);
    case "created_by":
    case "updated_by":
      return typeof value === "object" && value !== null && "display_label" in value
        ? toText(value.display_label)
        : "";
    default:
      return "";
  }
};

export const getExportCellValue = (
  node: NodeObject,
  edgeMetadata: EdgeMetadata,
  column: ExportColumn
): string => {
  switch (column.source) {
    case "core":
      return getCoreValue(node, column.name);
    case "attribute":
      return getAttributeValue(node[column.name], column.attributeKind);
    case "relationship":
      return getRelationshipValue(node[column.name]);
    case "metadata":
      return getMetadataValue(edgeMetadata, column.name);
  }
};
