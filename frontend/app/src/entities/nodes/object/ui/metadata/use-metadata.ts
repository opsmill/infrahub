import { useFormContext, useWatch } from "react-hook-form";
import * as R from "remeda";

import { BULK_METADATA_FIELD } from "@/shared/components/form/constants";
import type {
  FieldMetadataGroupId,
  FormBulkMetadataValue,
  FormFieldBulkMetadata,
  FormFieldMetadata,
  FormMetadataValue,
  FormOwnersValue,
} from "@/shared/components/form/type";

import type { MetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";

const metadataPathOf = (fieldName: string) => `${fieldName}.metadata`;

export const bulkFieldMetadataPathOf = (fieldName: string) =>
  `${BULK_METADATA_FIELD}.fields.${fieldName}`;

export function useFieldMetadata(fieldName: string) {
  const { getValues, setValue, formState } = useFormContext();
  const metadata: FormFieldMetadata | undefined = useWatch({ name: metadataPathOf(fieldName) });
  const startingMetadata: FormFieldMetadata | undefined =
    formState.defaultValues?.[fieldName]?.metadata;

  const setMetadata = (groupId: FieldMetadataGroupId, nextMetadata: FormMetadataValue) => {
    const fieldValue = getValues(fieldName);
    setValue(
      fieldName,
      { ...fieldValue, metadata: { ...fieldValue?.metadata, [groupId]: nextMetadata } },
      { shouldDirty: true }
    );
  };

  return {
    metadata,
    setMetadata,
    changesOf: (groupId: FieldMetadataGroupId) =>
      changesOf(startingMetadata?.[groupId], metadata?.[groupId]),
  };
}

export function useObjectMetadata(name: string) {
  const { setValue, formState } = useFormContext();
  const metadata: FormMetadataValue | undefined = useWatch({ name });
  const startingMetadata: FormMetadataValue | undefined = formState.defaultValues?.[name];

  const setMetadata = (nextMetadata: FormMetadataValue) => {
    setValue(name, nextMetadata, { shouldDirty: true });
  };

  return {
    metadata,
    setMetadata,
    changes: changesOf(startingMetadata, metadata),
  };
}

export function useBulkFieldMetadata(fieldName: string) {
  const { getValues, setValue } = useFormContext();
  const path = bulkFieldMetadataPathOf(fieldName);
  const metadata: FormFieldBulkMetadata | undefined = useWatch({ name: path });

  const setMetadata = (groupId: FieldMetadataGroupId, nextMetadata: FormBulkMetadataValue) => {
    setValue(path, { ...getValues(path), [groupId]: nextMetadata }, { shouldDirty: true });
  };

  return { metadata, setMetadata };
}

export function useBulkObjectMetadata(name: string) {
  const { setValue } = useFormContext();
  const metadata: FormBulkMetadataValue | undefined = useWatch({ name });

  const setMetadata = (nextMetadata: FormBulkMetadataValue) => {
    setValue(name, nextMetadata, { shouldDirty: true });
  };

  return { metadata, setMetadata };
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
