import { Sheet } from "@infrahub/ui";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  FieldMetadataForm,
  type FieldMetadataFormProps,
} from "@/entities/nodes/object/ui/metadata/field-metadata-form";

interface FieldMetadataEditSheetProps
  extends Pick<FieldMetadataFormProps, "objectData" | "fieldSchema" | "metadata"> {
  fieldLabel: string;
  isOpen: boolean;
  onOpenChange: (isOpen: boolean) => void;
}

export function FieldMetadataEditSheet({
  isOpen,
  onOpenChange,
  fieldLabel,
  fieldSchema,
  ...props
}: FieldMetadataEditSheetProps) {
  const { currentBranch } = useCurrentBranch();
  const close = () => onOpenChange(false);

  return (
    <Sheet isOpen={isOpen} onOpenChange={onOpenChange}>
      <div className="space-y-2">
        <Row className="justify-between">
          <span className="font-semibold text-lg">{fieldLabel}</span>
          <Row className="gap-1.5">
            <Icon icon="mdi:layers-triple" />
            {currentBranch.name}
          </Row>
        </Row>
        <div className="text-foreground-muted">Metadata</div>
      </div>
      <FieldMetadataForm fieldSchema={fieldSchema} onCancel={close} onSuccess={close} {...props} />
    </Sheet>
  );
}
