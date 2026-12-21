import { TriangleAlertIcon } from "lucide-react";
import { useWatch } from "react-hook-form";

import { Row } from "@/shared/components/container";
import { BULK_OBJECT_LINEAGE_METADATA_FIELD } from "@/shared/components/form/constants";
import type {
  BulkEdit,
  DynamicFieldProps,
  FormLineageMetadataSettings,
  FormOwnersValue,
  OwnerChoices,
} from "@/shared/components/form/type";

import { objectMetadataLabel } from "@/entities/nodes/object/ui/metadata/object-metadata-label";
import { bulkFieldLineageMetadataPathOf } from "@/entities/nodes/object/ui/metadata/use-lineage-metadata";

interface OwnersPart {
  name: string;
  label: string;
  choices: OwnerChoices;
}

interface BulkOwnersWarningProps {
  objectLineageMetadataSettings: FormLineageMetadataSettings;
  fields: Array<DynamicFieldProps>;
}

export function BulkOwnersWarning({
  objectLineageMetadataSettings,
  fields,
}: BulkOwnersWarningProps) {
  const parts: Array<OwnersPart> = [
    {
      name: BULK_OBJECT_LINEAGE_METADATA_FIELD,
      label: objectMetadataLabel(objectLineageMetadataSettings),
      choices: objectLineageMetadataSettings.lineageMetadataChoices.owners,
    },
    ...fields.flatMap((field) => {
      const ownSettings = field.lineageMetadataSettings?.own;
      if (!ownSettings || !field.metadataField || field.disabled) return [];
      return [
        {
          name: `${bulkFieldLineageMetadataPathOf(field.metadataField.name)}.own`,
          label: field.metadataField.label,
          choices: ownSettings.lineageMetadataChoices.owners,
        },
      ];
    }),
  ];
  const owners: Array<BulkEdit<FormOwnersValue> | undefined> = useWatch({
    name: parts.map(({ name }) => `${name}.owners`),
  });
  const labels = parts
    .filter(({ choices }, index) => stopsInheritingOwners({ owners: owners[index], choices }))
    .map(({ label }) => label);

  return (
    <div role="status">
      {labels.length > 0 && (
        <Row className="items-start gap-2 rounded-lg border border-warning-border bg-warning-surface px-3 py-2 text-warning-strong text-xs">
          <TriangleAlertIcon aria-hidden className="mt-px size-3.5 shrink-0 text-warning" />
          <p>Saving stops the selected objects from inheriting owners for: {labels.join(", ")}.</p>
        </Row>
      )}
    </div>
  );
}

interface StopsInheritingOwnersParams {
  owners: BulkEdit<FormOwnersValue> | undefined;
  choices: OwnerChoices;
}

function stopsInheritingOwners({ owners, choices }: StopsInheritingOwnersParams) {
  return (
    choices.inheritsWhenUnset && owners?.operation === "set" && owners.value.status !== "not-set"
  );
}
