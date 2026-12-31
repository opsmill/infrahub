import { Button, Tooltip } from "@infrahub/ui";
import { useNavigate } from "react-router";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";

import { ActiveObjectFilterTags } from "@/entities/nodes/object/ui/filters/active-object-filter-tags";
import { FilterSearchInput } from "@/entities/nodes/object/ui/filters/filter-search-input";
import { ObjectItemsHeader } from "@/entities/nodes/object/ui/object-items-header";
import { SortPicker } from "@/entities/nodes/sort/ui/sort-picker";
import type { Permission } from "@/entities/permission/domain/model/permission";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

export interface ProposedChangesManagerToolbarProps {
  schema: ModelSchema;
  permission: Permission;
}

export function ProposedChangesManagerToolbar({
  schema,
  permission,
}: ProposedChangesManagerToolbarProps) {
  const proposedChangeUrls = useProposedChangeUrls();

  const navigate = useNavigate();

  return (
    <>
      <ObjectItemsHeader schema={schema} />

      <Row className="p-2">
        <FilterSearchInput schema={schema} />

        <SortPicker schema={schema} />

        <ActiveObjectFilterTags schema={schema} className="p-0" />

        <Tooltip
          message={
            !permission.create.isAllowed ? (permission.create.message ?? undefined) : undefined
          }
        >
          <Button
            size="sm"
            isDisabledAndFocusable={!permission.create.isAllowed}
            onPress={() => navigate(proposedChangeUrls.create())}
            data-testid="add-proposed-changes-button"
            className="ml-auto"
          >
            <Icon icon="mdi:plus" className="text-sm" />
            New proposed change
          </Button>
        </Tooltip>
      </Row>
    </>
  );
}
