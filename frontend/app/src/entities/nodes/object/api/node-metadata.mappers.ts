import * as R from "remeda";

import { OwnerOrigin } from "@/shared/api/graphql/generated/types";

import type {
  LineageMetadataResponse,
  MetadataNodeResponse,
  NodeMetadataResponse,
  OwnershipResponse,
  TargetLineageMetadataResponse,
} from "@/entities/nodes/object/api/get-node-metadata-from-api";
import type {
  LineageMetadata,
  LineageMetadataNodes,
  NodeMetadata,
  Ownership,
  OwnershipOrigin,
  TargetLineageMetadata,
} from "@/entities/nodes/object/domain/model/node-metadata";

function toNodeCore({ id, kind, display_label, hfid, is_deleted }: MetadataNodeResponse) {
  if (is_deleted || !kind) return null;

  return { id, display_label, hfid, __typename: kind };
}

function toLineageMetadataNodes(metadataNodes: MetadataNodeResponse[]): LineageMetadataNodes {
  return {
    nodes: metadataNodes.map(toNodeCore).filter((node) => node !== null),
    deletedIds: metadataNodes.filter((node) => toNodeCore(node) === null).map(({ id }) => id),
  };
}

function toOrigin({ origin, origin_node }: OwnershipResponse): OwnershipOrigin | null {
  const node = origin_node && toNodeCore(origin_node);

  switch (origin) {
    case null:
      return null;
    case OwnerOrigin.SELF:
      return { from: "self" };
    case OwnerOrigin.PROFILE:
      return { from: "profile", node };
    case OwnerOrigin.TEMPLATE:
      return { from: "template", node };
    case OwnerOrigin.PARENT:
      return { from: "parent", node };
    case OwnerOrigin.OBJECT:
      return { from: "object" };
  }
}

function toOwnership(ownership: OwnershipResponse): Ownership {
  const origin = toOrigin(ownership);
  if (!origin) return { status: "not-set" };
  if (ownership.owners.length === 0) return { status: "no-owner", origin };

  return { status: "has-owners", origin, owners: toLineageMetadataNodes(ownership.owners) };
}

export function toLineageMetadata({
  ownership,
  sources,
}: LineageMetadataResponse): LineageMetadata {
  return {
    ownership: ownership && toOwnership(ownership),
    sources: toLineageMetadataNodes(sources),
  };
}

export function toTargetLineageMetadata({
  target_ownership,
  target_sources,
  target_field_ownership,
  target_field_sources,
}: TargetLineageMetadataResponse): TargetLineageMetadata {
  const fieldOwnerships = target_field_ownership ?? [];
  const fieldSources = target_field_sources ?? [];
  const fieldNames = R.unique([...fieldOwnerships, ...fieldSources].map(({ field }) => field));

  return {
    object: toLineageMetadata({
      ownership: target_ownership ?? null,
      sources: target_sources ?? [],
    }),
    fields: Object.fromEntries(
      fieldNames.map((fieldName) => [
        fieldName,
        toLineageMetadata({
          ownership: fieldOwnerships.find(({ field }) => field === fieldName)?.ownership ?? null,
          sources: fieldSources.find(({ field }) => field === fieldName)?.sources ?? [],
        }),
      ])
    ),
  };
}

export function mapToNodeMetadata({
  ownership,
  sources,
  ...dates
}: NodeMetadataResponse): NodeMetadata {
  return { ...dates, ...toLineageMetadata({ ownership, sources }) };
}
