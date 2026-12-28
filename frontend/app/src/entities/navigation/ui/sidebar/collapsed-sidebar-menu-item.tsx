import { Button, LinkButton, Tooltip } from "@infrahub/ui";

import { Icon } from "@/shared/components/display/icon";

export interface CollapsedSidebarMenuItemProps {
  href?: string;
  tooltipContent: string;
  icon: string;
}

export function CollapsedSidebarMenuItem({
  icon,
  tooltipContent,
  href,
}: CollapsedSidebarMenuItemProps) {
  const iconElement = <Icon icon={icon} className="text-base" />;

  return (
    <Tooltip message={tooltipContent} placement="right">
      {href ? (
        <LinkButton variant="ghost" shape="square" aria-label={tooltipContent} href={href}>
          {iconElement}
        </LinkButton>
      ) : (
        <Button variant="ghost" shape="square" aria-label={tooltipContent}>
          {iconElement}
        </Button>
      )}
    </Tooltip>
  );
}
