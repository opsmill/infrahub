import { Checkbox, LinkButton, Tooltip } from "@infrahub/ui";
import type { PressEvent } from "react-aria-components";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import type { AppHrefOptions } from "@/entities/navigation/ui/routing/use-app-href";
import { StickyLeftCell } from "@/entities/nodes/object/ui/object-table/cells/style";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";

export interface TableIdentifierCellProps {
  objectKind: string;
  objectId: string;
  label: React.ReactNode;
  /**
   * Full text to show on hover. Only needed when `label` is composed markup rather
   * than a plain string — a string label is used as its own tooltip.
   */
  tooltipLabel?: string;
  isSelected?: boolean;
  onClickCheckbox?: (e: PressEvent) => void;
  hrefOptions?: AppHrefOptions;
}

export function TableIdentifierCell({
  objectKind,
  objectId,
  label,
  tooltipLabel,
  isSelected,
  onClickCheckbox,
  hrefOptions,
}: TableIdentifierCellProps) {
  const objectUrls = useObjectUrls();

  const { isAuthenticated } = useAuth();

  return (
    <StickyLeftCell data-testid="identifier-cell">
      {isAuthenticated && <Checkbox isSelected={isSelected} onPress={onClickCheckbox} />}

      {/* The label is truncated to keep the sticky column from covering the row
          actions, so surface the full value on hover. `Tooltip` renders its children
          untouched when `message` is empty, so a composed label with no
          `tooltipLabel` simply gets no tooltip. */}
      <Tooltip message={tooltipLabel ?? (typeof label === "string" ? label : undefined)}>
        <LinkButton
          variant="ghost"
          size="sm"
          href={objectUrls.details(objectKind, objectId, hrefOptions)}
          className="-mx-1 min-w-0 shrink rounded-xl px-2 text-accent hover:underline"
        >
          {/* The button is a flex container, where `text-overflow` has no effect, so
              the ellipsis has to live on a child of it. */}
          <span className="truncate">{label}</span>
        </LinkButton>
      </Tooltip>
    </StickyLeftCell>
  );
}
