import { Button, Menu, MenuItem, MenuTrigger, Popover } from "@infrahub/ui";

import { Icon } from "@/shared/components/display/icon";
import { INFRAHUB_DOC_LOCAL } from "@/shared/config/config";

import { MENU_EXCLUDELIST } from "@/entities/navigation/domain/model/menu";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

type SchemaHelpMenuProps = {
  schema: ModelSchema;
};

export const SchemaHelpMenu = ({ schema }: SchemaHelpMenuProps) => {
  const objectUrls = useObjectUrls();

  const isListViewDisabled = MENU_EXCLUDELIST.includes(schema.kind as string);

  const documentationUrl = schema.documentation
    ? schema.documentation.startsWith("http")
      ? schema.documentation
      : `${INFRAHUB_DOC_LOCAL}${schema.documentation}`
    : INFRAHUB_DOC_LOCAL;

  return (
    <MenuTrigger>
      <Button size="xs" shape="circle" variant="outline" data-testid="schema-help-menu-trigger">
        ?
      </Button>

      <Popover placement="bottom end">
        <Menu data-testid="schema-help-menu-content">
          <MenuItem isDisabled={!schema.documentation} href={documentationUrl} target="_blank">
            <Icon icon="mdi:book-open-variant-outline" className="text-lg text-accent" />
            Documentation
            <Icon icon="mdi:open-in-new" />
          </MenuItem>

          <MenuItem
            isDisabled={isListViewDisabled}
            href={objectUrls.details(schema.kind as string)}
          >
            <Icon icon="mdi:table-eye" className="text-lg text-accent" />
            Open list view
          </MenuItem>
        </Menu>
      </Popover>
    </MenuTrigger>
  );
};
