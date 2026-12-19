import { Button, Popover, PopoverTrigger } from "@infrahub/ui";
import type React from "react";

import { Row } from "@/shared/components/container";
import { HoverReveal } from "@/shared/components/display/hover-reveal";
import { Icon } from "@/shared/components/display/icon";

import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { FieldSchemaIcon } from "@/entities/schema/ui/field-schema-icon";
import { useFieldLabel } from "@/entities/schema/ui/hooks/use-field-label";

interface FieldMetadataPopoverProps {
  fieldSchema?: AttributeSchema | RelationshipSchema;
  action?: React.ReactNode;
  trigger?: React.ReactNode;
  revealOnHover?: boolean;
  onOpenChange?: (isOpen: boolean) => void;
  children: React.ReactNode;
}

export function FieldMetadataPopover({
  fieldSchema,
  action,
  trigger,
  revealOnHover = false,
  onOpenChange,
  children,
}: FieldMetadataPopoverProps) {
  return (
    <PopoverTrigger onOpenChange={onOpenChange}>
      {trigger ?? <ViewMetadataButton revealOnHover={revealOnHover} />}

      <Popover data-testid="metadata-tooltip" className="w-80 overflow-y-auto">
        <FieldMetadataHeader fieldSchema={fieldSchema} action={action} />

        {children}
      </Popover>
    </PopoverTrigger>
  );
}

function ViewMetadataButton({ revealOnHover }: { revealOnHover: boolean }) {
  const button = (
    <Button
      size="xs"
      shape="circle"
      variant="ghost"
      className="text-foreground-muted"
      aria-label="View metadata"
    >
      <Icon icon="mdi:information-slab-circle-outline" />
    </Button>
  );

  if (!revealOnHover) return button;

  return <HoverReveal showOnTouch>{button}</HoverReveal>;
}

interface FieldMetadataHeaderProps {
  fieldSchema?: AttributeSchema | RelationshipSchema;
  action?: React.ReactNode;
}

function FieldMetadataHeader({ fieldSchema, action }: FieldMetadataHeaderProps) {
  if (!fieldSchema && !action) return null;

  return (
    <Row className="h-8 justify-between border-border-strong border-b pr-1 pl-2 text-xs">
      {fieldSchema && <FieldMetadataTitle fieldSchema={fieldSchema} />}
      {action}
    </Row>
  );
}

function FieldMetadataTitle({
  fieldSchema,
}: {
  fieldSchema: AttributeSchema | RelationshipSchema;
}) {
  const fieldLabel = useFieldLabel(fieldSchema);

  return (
    <Row className="min-w-0 gap-1.5 font-medium">
      <FieldSchemaIcon fieldSchema={fieldSchema} className="text-foreground-muted" />
      <span className="truncate">{fieldLabel}</span>
    </Row>
  );
}
