import { Button, Popover, PopoverTrigger, Tooltip } from "@infrahub/ui";
import { FileBoxIcon } from "lucide-react";
import React from "react";

import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { Link } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";

import type { Source } from "./data";

export function NodeLink({
  children,
  className,
  to = "#",
}: {
  children: React.ReactNode;
  className?: string;
  to?: string;
}) {
  return (
    <Link to={to} className={classNames("min-w-0 break-words", className)}>
      {children}
    </Link>
  );
}

export type Special = { kind: "profile" | "template"; label: string; url?: string };

export const isSpecialSource = (source: Source | null): source is Source & Special =>
  source?.kind === "profile" || source?.kind === "template";

/** Today's profile and template badges. */
export function SpecialBadge({ special }: { special: Special }) {
  return (
    <NodeLink to={special.url}>
      {special.kind === "profile" ? (
        <Badge variant="green" className="font-normal hover:underline">
          <Icon icon="mdi:shape-plus-outline" className="mr-1" /> {special.label}
        </Badge>
      ) : (
        <Badge variant="blue" className="font-normal hover:underline">
          <FileBoxIcon className="mr-1 size-3" /> {special.label}
        </Badge>
      )}
    </NodeLink>
  );
}

/** A name on one line; the full name shows in a tooltip only when it is cut off. */
export function Name({
  label,
  to,
  fill = false,
}: {
  label: string;
  to?: string;
  /** Takes the whole width it is given instead of stopping at the table cell's cap. */
  fill?: boolean;
}) {
  const ref = React.useRef<HTMLSpanElement>(null);
  const [isOpen, setIsOpen] = React.useState(false);
  const onOpenChange = (open: boolean) => {
    const element = ref.current;
    setIsOpen(open && !!element && element.scrollWidth > element.clientWidth);
  };
  return (
    <Tooltip message={label} isOpen={isOpen} onOpenChange={onOpenChange}>
      <NodeLink to={to} className={classNames("block truncate", fill ? "max-w-full" : "max-w-52")}>
        <span ref={ref} className="block truncate">
          {label}
        </span>
      </NodeLink>
    </Tooltip>
  );
}

const REVEAL_ON_ROW_HOVER =
  "in-aria-expanded:opacity-100 in-focus-visible:opacity-100 opacity-0 group-hover/metadata:opacity-100 [@media(hover:none)]:opacity-100";

export function MetadataPopover({
  label,
  revealOnHover = true,
  children,
}: {
  label: string;
  revealOnHover?: boolean;
  children: React.ReactNode;
}) {
  return (
    <PopoverTrigger>
      <Button
        size="xs"
        shape="circle"
        variant="ghost"
        className="text-foreground-muted"
        aria-label={label}
      >
        <Icon
          icon="mdi:information-slab-circle-outline"
          className={revealOnHover ? REVEAL_ON_ROW_HOVER : undefined}
        />
      </Button>

      <Popover className="max-w-[min(26rem,calc(100vw-2rem))] overflow-y-auto overscroll-contain text-sm">
        {children}
      </Popover>
    </PopoverTrigger>
  );
}

export function PopoverHeader({
  title,
  icon,
  onEdit,
}: {
  title: string;
  icon?: React.ReactNode;
  onEdit?: () => void;
}) {
  return (
    <div className="flex min-h-9 items-center justify-between gap-4 border-border-strong border-b p-1 pl-2">
      <div className="flex min-w-0 items-center gap-1.5 font-semibold text-sm">
        {icon && <span className="flex shrink-0 text-foreground-muted">{icon}</span>}
        <span className="truncate">{title}</span>
      </div>
      {onEdit && (
        <Button
          variant="ghost"
          size="xs"
          shape="circle"
          onPress={onEdit}
          aria-label="Edit metadata"
        >
          <Icon icon="mdi:pencil" className="text-custom-blue-500" />
        </Button>
      )}
    </div>
  );
}
