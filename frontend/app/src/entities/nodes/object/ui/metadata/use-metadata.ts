import { useFormContext, useWatch } from "react-hook-form";
import * as R from "remeda";

import { OBJECT_METADATA_FIELD } from "@/shared/components/form/constants";
import type { FormMetadataValue, FormOwnersValue } from "@/shared/components/form/type";

import type { MetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";

const metadataPathOf = (fieldName: string) => `${fieldName}.metadata`;

export function isMetadataSet(metadata: FormMetadataValue | undefined): boolean {
  if (!metadata) return false;
  const sourceCount = metadata.sources.nodes.length + metadata.sources.deletedIds.length;
  return metadata.owners.status !== "not-set" || sourceCount > 0;
}

export function useFieldMetadata(fieldName: string) {
  const { getValues, setValue, formState } = useFormContext();
  const metadata: FormMetadataValue | undefined = useWatch({ name: metadataPathOf(fieldName) });
  const startingMetadata: FormMetadataValue | undefined =
    formState.defaultValues?.[fieldName]?.metadata;

  const setMetadata = (nextMetadata: FormMetadataValue) => {
    setValue(fieldName, { ...getValues(fieldName), metadata: nextMetadata }, { shouldDirty: true });
  };

  return {
    metadata,
    setMetadata,
    changes: changesOf(startingMetadata, metadata),
  };
}

export function useObjectMetadata() {
  const { setValue, formState } = useFormContext();
  const metadata: FormMetadataValue | undefined = useWatch({ name: OBJECT_METADATA_FIELD });
  const startingMetadata: FormMetadataValue | undefined =
    formState.defaultValues?.[OBJECT_METADATA_FIELD];

  const setMetadata = (nextMetadata: FormMetadataValue) => {
    setValue(OBJECT_METADATA_FIELD, nextMetadata, { shouldDirty: true });
  };

  return {
    metadata,
    setMetadata,
    changes: changesOf(startingMetadata, metadata),
  };
}

export interface MetadataChanges {
  owners: boolean;
  sources: boolean;
}

function changesOf(
  starting: FormMetadataValue | undefined,
  current: FormMetadataValue | undefined
): MetadataChanges {
  if (!starting || !current) return { owners: false, sources: false };
  return {
    owners: !isSameOwners(starting.owners, current.owners),
    sources: !isSameNodes(starting.sources, current.sources),
  };
}

function isSameOwners(left: FormOwnersValue, right: FormOwnersValue) {
  if (left.status !== right.status) return false;
  if (left.status !== "has-owners" || right.status !== "has-owners") return true;
  return isSameNodes(left.owners, right.owners);
}

function isSameNodes(left: MetadataNodes, right: MetadataNodes) {
  const idsOf = (nodes: MetadataNodes) =>
    [...nodes.nodes.map((node) => node.id), ...nodes.deletedIds].sort();
  return R.isDeepEqual(idsOf(left), idsOf(right));
}
