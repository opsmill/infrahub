import { Tooltip } from "@infrahub/ui";
import React from "react";
import { Button, DialogTrigger } from "react-aria-components";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";
import { FieldSchemaIcon } from "@/entities/schema/ui/field-schema-icon";
import { useFieldLabel } from "@/entities/schema/ui/hooks/use-field-label";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import { SchemaViewerModal } from "@/entities/schema/ui/schema-viewer-modal";

interface ObjectDataRowProps {
  fieldSchema: AttributeSchema | RelationshipSchema;
  value: React.ReactNode;
  /** Shown under the value, at the full width of the value column. */
  details?: React.ReactNode;
  objectKind: string;
  className?: string;
}

export function ObjectDataRow({
  value,
  details,
  className,
  objectKind,
  fieldSchema,
}: ObjectDataRowProps) {
  const { schema } = useSchema(objectKind);
  const isRelationship = isRelationshipSchema(fieldSchema);
  const { labelRef, tooltipProps } = useTruncationTooltip();
  const fieldName = useFieldLabel(fieldSchema);
  const defaultTab = isRelationship ? "relationships" : "attributes";

  return (
    <div className={classNames("grid grid-cols-detail-row gap-4 px-3 py-2 text-sm", className)}>
      <dt className="flex h-8 min-w-0 items-center font-medium text-foreground-muted">
        {schema ? (
          <DialogTrigger>
            <Tooltip message={fieldName} {...tooltipProps}>
              <Button className="group flex min-w-0 cursor-pointer items-center gap-1.5 data-hovered:text-accent">
                <FieldSchemaIcon fieldSchema={fieldSchema} />
                <span ref={labelRef} className="truncate">
                  {fieldName}
                </span>
                <Icon icon="mdi:code-json" className="invisible shrink-0 group-hover:visible" />
              </Button>
            </Tooltip>

            <SchemaViewerModal
              schema={schema}
              defaultTab={defaultTab}
              targetField={fieldSchema.name}
            />
          </DialogTrigger>
        ) : (
          <Row className="min-w-0 gap-1.5">
            <FieldSchemaIcon fieldSchema={fieldSchema} />
            <span className="truncate">{fieldName}</span>
          </Row>
        )}
      </dt>
      <dd className="min-w-0 text-foreground">
        <Row className="min-h-8">{value}</Row>
        {details}
      </dd>
    </div>
  );
}

function useTruncationTooltip() {
  const labelRef = React.useRef<HTMLSpanElement>(null);
  const [isOpen, setIsOpen] = React.useState(false);

  const onOpenChange = (open: boolean) => {
    const label = labelRef.current;
    setIsOpen(open && !!label && label.scrollWidth > label.clientWidth);
  };

  return { labelRef, tooltipProps: { isOpen, onOpenChange } };
}
