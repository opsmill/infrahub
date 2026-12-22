import { useFormContext, useWatch } from "react-hook-form";

import { BULK_LINEAGE_METADATA_FIELD } from "@/shared/components/form/constants";
import type {
  FormBulkLineageMetadataValue,
  FormFieldBulkLineageMetadata,
  FormFieldLineageMetadata,
  FormLineageMetadataValue,
  LineageMetadataScope,
} from "@/shared/components/form/type";

import { getLineageMetadataChanges } from "@/entities/nodes/object/domain/rules/get-lineage-metadata-changes";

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
      getLineageMetadataChanges(initialLineageMetadata?.[scope], metadata?.[scope]),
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
    changes: getLineageMetadataChanges(initialLineageMetadata, metadata),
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
