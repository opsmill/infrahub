import { Button, type ButtonProps, Menu, MenuItem, MenuTrigger, Popover } from "@infrahub/ui";

import { Icon } from "@/shared/components/display/icon";
import { QSP } from "@/shared/config/qsp";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import { getDocumentationUrl } from "@/entities/nodes/object/ui/routing/object-urls";

interface ObjectHelpButtonProps extends ButtonProps {
  className?: string;
  documentationUrl?: string | null;
  kind?: string | null;
}

export const ObjectHelpButton = ({ documentationUrl, kind, ...props }: ObjectHelpButtonProps) => {
  const href = useAppHref();

  const docFullUrl = documentationUrl ? getDocumentationUrl(documentationUrl) : "";

  return (
    <MenuTrigger>
      <Button variant="outline" size="xs" shape="circle" {...props}>
        ?
      </Button>

      <Popover placement="bottom end">
        <Menu>
          <MenuItem
            isDisabled={!documentationUrl}
            href={docFullUrl}
            target="_blank"
            rel="noreferrer"
          >
            <Icon icon="mdi:book-open-variant-outline" className="text-lg" />
            Documentation
            <Icon icon="mdi:open-in-new" />
          </MenuItem>

          <MenuItem isDisabled={!kind} href={href("/schema", { query: { [QSP.KIND]: kind } })}>
            <Icon icon="mdi:code-json" className="text-lg" />
            Schema
          </MenuItem>
        </Menu>
      </Popover>
    </MenuTrigger>
  );
};
