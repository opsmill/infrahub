import { MenuItem, MenuSection } from "@infrahub/ui";
import type React from "react";
import { Fragment } from "react";

import type { NodeTargetingDefinition } from "@/entities/groups/domain/model/node-targeting-definition";

const LOAD_FAILED_ITEM_ID = "load-failed";
const LOAD_FAILED_TOOLTIP = "Open the menu again to retry.";

export interface RunForNodeMenuSectionProps {
  title: string;
  isAllowed: boolean;
  definitions: NodeTargetingDefinition[] | undefined;
  isLoadFailed?: boolean;
  loadFailedLabel?: string;
  renderItem: (definition: NodeTargetingDefinition) => React.ReactNode;
}

export function RunForNodeMenuSection({
  title,
  isAllowed,
  definitions = [],
  isLoadFailed,
  loadFailedLabel,
  renderItem,
}: RunForNodeMenuSectionProps) {
  if (!isAllowed) return null;

  if (isLoadFailed && loadFailedLabel) {
    return (
      <MenuSection title={title}>
        <MenuItem
          id={LOAD_FAILED_ITEM_ID}
          textValue={loadFailedLabel}
          isDisabled
          tooltip={LOAD_FAILED_TOOLTIP}
        >
          <span>{loadFailedLabel}</span>
        </MenuItem>
      </MenuSection>
    );
  }

  if (definitions.length === 0) return null;

  return (
    <MenuSection title={title}>
      {definitions.map((definition) => (
        <Fragment key={definition.id}>{renderItem(definition)}</Fragment>
      ))}
    </MenuSection>
  );
}
