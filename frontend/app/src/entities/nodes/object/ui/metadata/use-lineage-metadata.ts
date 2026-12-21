import { useFormContext, useWatch } from "react-hook-form";
import * as R from "remeda";

import { BULK_LINEAGE_METADATA_FIELD } from "@/shared/components/form/constants";
import type {
  FormBulkLineageMetadataValue,
  FormFieldBulkLineageMetadata,
  FormFieldLineageMetadata,
  FormLineageMetadataValue,
  FormOwnersValue,
  LineageMetadataScope,
} from "@/shared/components/form/type";

import type { LineageMetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import type { LineageMetadataChanges } from "@/entities/nodes/object/ui/metadata/lineage-metadata-summary";

const lineageMetadataPathOf = (fieldName: string) => `${fieldName}.metadata`;

export const bulkFieldLineageMetadataPathOf = (fieldName: string) =>
  `${BULK_LINEAGE_METADATA_FIELD}.fields.${fieldName}`;

export function useFieldLineageMetadata(fieldName: string) {
  const { getValues, setValue, formState } = useFormContext();
  const metadata: FormFieldLineageMetadata | undefined = useWatch({
    name: lineageMetadataPathOf(fieldName),
  });
  const initialLineageMetadata: FormFieldLineageMetadata | undefined =
    formState.defaultValues?.[fieldName]?.metadata;

  const setMetadata = (scope: LineageMetadataScope, nextMetadata: FormLineageMetadataValue) => {
    const fieldValue = getValues(fieldName);
    setValue(
      fieldName,
      { ...fieldValue, metadata: { ...fieldValue?.metadata, [scope]: nextMetadata } },
      { shouldDirty: true }
    );
  };

  return {
    metadata,
    setMetadata,
    changesOf: (scope: LineageMetadataScope) =>
      changesOf(initialLineageMetadata?.[scope], metadata?.[scope]),
  };
}

export function useObjectLineageMetadata(name: string) {
  const { setValue, formState } = useFormContext();
  const metadata: FormLineageMetadataValue | undefined = useWatch({ name });
  const initialLineageMetadata: FormLineageMetadataValue | undefined =
    formState.defaultValues?.[name];

  const setMetadata = (nextMetadata: FormLineageMetadataValue) => {
    setValue(name, nextMetadata, { shouldDirty: true });
  };

  return {
    metadata,
    setMetadata,
    changes: changesOf(initialLineageMetadata, metadata),
  };
}

export function useBulkFieldLineageMetadata(fieldName: string) {
  const { getValues, setValue } = useFormContext();
  const path = bulkFieldLineageMetadataPathOf(fieldName);
  const metadata: FormFieldBulkLineageMetadata | undefined = useWatch({ name: path });

  const setMetadata = (scope: LineageMetadataScope, nextMetadata: FormBulkLineageMetadataValue) => {
    setValue(path, { ...getValues(path), [scope]: nextMetadata }, { shouldDirty: true });
  };

  return { metadata, setMetadata };
}

export function useBulkObjectLineageMetadata(name: string) {
  const { setValue } = useFormContext();
  const metadata: FormBulkLineageMetadataValue | undefined = useWatch({ name });

  const setMetadata = (nextMetadata: FormBulkLineageMetadataValue) => {
    setValue(name, nextMetadata, { shouldDirty: true });
  };

  return { metadata, setMetadata };
}

function changesOf(
  initial: FormLineageMetadataValue | undefined,
  current: FormLineageMetadataValue | undefined
): LineageMetadataChanges {
  if (!initial || !current) return { owners: false, sources: false };
  return {
    owners: !isSameOwners(initial.owners, current.owners),
    sources: !isSameNodes(initial.sources, current.sources),
  };
}

function isSameOwners(left: FormOwnersValue, right: FormOwnersValue) {
  if (left.status !== right.status) return false;
  if (left.status !== "has-owners" || right.status !== "has-owners") return true;
  return isSameNodes(left.owners, right.owners);
}

function isSameNodes(left: LineageMetadataNodes, right: LineageMetadataNodes) {
  const idsOf = (nodes: LineageMetadataNodes) =>
    [...nodes.nodes.map((node) => node.id), ...nodes.deletedIds].sort();
  return R.isDeepEqual(idsOf(left), idsOf(right));
}
