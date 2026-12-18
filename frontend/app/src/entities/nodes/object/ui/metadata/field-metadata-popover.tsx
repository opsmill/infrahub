import { Button, Popover, PopoverTrigger } from "@infrahub/ui";
import type React from "react";

import { HoverReveal } from "@/shared/components/display/hover-reveal";
import { Icon } from "@/shared/components/display/icon";

interface FieldMetadataPopoverProps {
  title?: string;
  action?: React.ReactNode;
  revealOnHover?: boolean;
  children: React.ReactNode;
}

export function FieldMetadataPopover({
  title,
  action,
  revealOnHover = false,
  children,
}: FieldMetadataPopoverProps) {
  const button = (
    <Button
      size="xs"
      shape="circle"
      variant="ghost"
      className="text-foreground-muted"
      aria-label="View metadata"
      data-testid="view-metadata-button"
    >
      <Icon icon="mdi:information-slab-circle-outline" />
    </Button>
  );

  return (
    <PopoverTrigger>
      {revealOnHover ? <HoverReveal showOnTouch>{button}</HoverReveal> : button}

      <Popover data-testid="metadata-tooltip" className="w-80 overflow-y-auto">
        <FieldMetadataHeader title={title} action={action} />

        {children}
      </Popover>
    </PopoverTrigger>
  );
}

interface FieldMetadataHeaderProps {
  title?: string;
  action?: React.ReactNode;
}

export function FieldMetadataHeader({ title, action }: FieldMetadataHeaderProps) {
  if (!title && !action) return null;

  return (
    <div className="flex items-center justify-between border-border-strong border-b p-1 pl-2">
      <div className="font-semibold text-sm">{title}</div>
      {action}
    </div>
  );
}
