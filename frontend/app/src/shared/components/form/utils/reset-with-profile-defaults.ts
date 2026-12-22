import type { FieldValues, UseFormReturn } from "react-hook-form";
import * as R from "remeda";

import {
  OBJECT_LINEAGE_METADATA_FIELD,
  TARGET_LINEAGE_METADATA_FIELD,
} from "@/shared/components/form/constants";
import type {
  FormFieldLineageMetadata,
  FormLineageMetadataValue,
} from "@/shared/components/form/type";

import { getLineageMetadataChanges } from "@/entities/nodes/object/domain/rules/get-lineage-metadata-changes";

function mergeMetadata(
  initial: FormLineageMetadataValue | undefined,
  current: FormLineageMetadataValue | undefined,
  next: FormLineageMetadataValue
) {
  if (!initial || !current) return next;
  const changes = getLineageMetadataChanges(initial, current);
  return {
    owners: changes.owners ? current.owners : next.owners,
    sources: changes.sources ? current.sources : next.sources,
  };
}

export function mergeProfileDefaults(
  previous: FieldValues,
  current: FieldValues,
  defaults: FieldValues
) {
  return R.mapValues(defaults, (next, name) => {
    const initial = previous[name];
    const edited = current[name];
    if (!initial || !edited || !next) return next;
    if (name === OBJECT_LINEAGE_METADATA_FIELD || name === TARGET_LINEAGE_METADATA_FIELD) {
      return mergeMetadata(initial, edited, next);
    }

    const valueChanged =
      !R.isDeepEqual(initial.value, edited.value) || !R.isDeepEqual(initial.source, edited.source);
    const field = valueChanged ? { ...next, value: edited.value, source: edited.source } : next;
    if (!next.metadata) return field;
    return {
      ...field,
      metadata: R.mapValues(
        next.metadata as FormFieldLineageMetadata,
        (metadata, scope) =>
          metadata && mergeMetadata(initial.metadata?.[scope], edited.metadata?.[scope], metadata)
      ),
    };
  });
}

export function resetWithProfileDefaults(form: UseFormReturn, defaults: FieldValues) {
  const values = mergeProfileDefaults(
    form.formState.defaultValues ?? {},
    form.getValues(),
    defaults
  );
  form.reset(defaults);
  for (const [name, value] of Object.entries(values)) {
    if (!R.isDeepEqual(value, defaults[name])) form.setValue(name, value, { shouldDirty: true });
  }
}
