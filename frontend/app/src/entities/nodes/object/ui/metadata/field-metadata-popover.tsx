import { Button, Popover, PopoverTrigger } from "@infrahub/ui";
import type React from "react";

import { HoverReveal } from "@/shared/components/display/hover-reveal";
import { Icon } from "@/shared/components/display/icon";
import { PropertyList } from "@/shared/components/table/property-list";
import { Link } from "@/shared/components/ui/link";
import { useFormatDate } from "@/shared/context/date-preferences-context";

import type {
  NodeAttributeMetadata,
  NodeCore,
  NodeRelationshipMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import {
  ProfileBadge,
  TemplateBadge,
} from "@/entities/nodes/object/ui/metadata/profile-template-badges";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface FieldMetadataPopoverProps {
  metadata: NodeAttributeMetadata | NodeRelationshipMetadata;
  title?: string;
  action?: React.ReactNode;
  revealOnHover?: boolean;
}

export function FieldMetadataPopover({
  metadata,
  title,
  action,
  revealOnHover = false,
}: FieldMetadataPopoverProps) {
  const { source, owner, updated_at: updatedAt, is_protected: isProtected } = metadata;
  const { formatDate } = useFormatDate();

  const items = [
    {
      name: "Source",
      value: <SourceValue source={source} />,
    },
    {
      name: "Updated at",
      value: updatedAt ? formatDate(updatedAt, "datetime") : "-",
    },
    {
      name: "Update time",
      value: updatedAt ? formatDate(updatedAt, "relative") : "-",
    },
    {
      name: "Owner",
      value: owner ? (
        <Link to={getObjectDetailsUrl(owner.__typename, owner.id)}>{getNodeLabel(owner)}</Link>
      ) : (
        "-"
      ),
    },
    {
      name: "Is protected",
      value: isProtected ? "True" : "False",
    },
  ];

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

      <Popover data-testid="metadata-tooltip">
        <FieldMetadataHeader title={title} action={action} />

        <PropertyList properties={items} valueClassName="text-right" />
      </Popover>
    </PopoverTrigger>
  );
}

interface FieldMetadataHeaderProps {
  title?: string;
  action?: React.ReactNode;
}

function FieldMetadataHeader({ title, action }: FieldMetadataHeaderProps) {
  if (!title && !action) return null;

  return (
    <div className="flex items-center justify-between border-border-strong border-b p-1 pl-2">
      <div className="font-semibold text-sm">{title}</div>
      {action}
    </div>
  );
}

function SourceValue({ source }: { source: NodeCore | null }) {
  const { isProfile, isTemplate } = useSchema(source?.__typename);

  if (!source) return "-";
  if (isProfile) return <ProfileBadge node={source} />;
  if (isTemplate) return <TemplateBadge node={source} />;

  return <Link to={getObjectDetailsUrl(source.__typename, source.id)}>{getNodeLabel(source)}</Link>;
}
