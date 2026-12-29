import { CheckIcon, ChevronRightIcon } from "lucide-react";
import React from "react";
import {
  Header as AriaHeader,
  Menu as AriaMenu,
  MenuItem as AriaMenuItem,
  type MenuItemProps as AriaMenuItemProps,
  type MenuProps as AriaMenuProps,
  MenuSection as AriaMenuSection,
  type MenuSectionProps as AriaMenuSectionProps,
  MenuTrigger as AriaMenuTrigger,
  Separator as AriaSeparator,
  type SeparatorProps as AriaSeparatorProps,
  SubmenuTrigger as AriaSubmenuTrigger,
  Collection,
  Text,
} from "react-aria-components";
import { cn, tv, type VariantProps } from "tailwind-variants";

import { composeAriaClassName } from "../../utils/compose-aria-class-name";
import { Tooltip, type TooltipProps } from "../tooltip/tooltip";

export const MenuTrigger = AriaMenuTrigger;
export const SubmenuTrigger = AriaSubmenuTrigger;

const menuItemStyles = tv({
  base: [
    "flex min-w-40 cursor-pointer select-none items-center gap-2 rounded-lg border border-transparent px-2 py-1 text-sm text-subtle outline-hidden",
    "data-disabled:pointer-events-none data-disabled:opacity-50",
    "[&_svg:not([class*='size-'])]:size-3.5 [&_svg]:pointer-events-none [&_svg]:shrink-0",
  ],
  variants: {
    variant: {
      action: [
        "bg-input shadow-sm transition-colors [&:not(:last-child)]:mb-0.5",
        "data-focused:border-sky-200 data-focused:bg-sky-50 data-focused:text-sky-700",
        "dark:data-focused:border-sky-300/25 dark:data-focused:bg-sky-300/10 dark:data-focused:text-sky-300",
      ],
      picker: ["rounded-lg", "data-focused:bg-highlight data-focused:text-highlight-foreground"],
    },
  },
  defaultVariants: { variant: "action" },
});

type MenuVariants = VariantProps<typeof menuItemStyles>;

const MenuVariantContext = React.createContext<MenuVariants["variant"]>("action");

export interface MenuProps<T> extends AriaMenuProps<T>, MenuVariants {
  emptyMessage?: React.ReactNode;
}

export function Menu<T extends object>({
  className,
  variant,
  emptyMessage,
  ...props
}: MenuProps<T>) {
  const resolvedVariant = variant ?? React.use(MenuVariantContext);

  return (
    <MenuVariantContext.Provider value={resolvedVariant}>
      <AriaMenu
        className={composeAriaClassName(
          className,
          cn(
            "no-scrollbar max-h-[inherit] overflow-auto p-1 outline-hidden",
            // A separator after a section already spaces it, so the margin would double the gap.
            "*:[[role='group']:has(+:not([role='separator']))]:mb-2"
          )
        )}
        renderEmptyState={
          emptyMessage === undefined
            ? undefined
            : () => <div className="px-2 py-1 text-sm text-subtle-muted">{emptyMessage}</div>
        }
        {...props}
      />
    </MenuVariantContext.Provider>
  );
}

export interface MenuItemProps extends AriaMenuItemProps {
  tooltip?: TooltipProps["message"];
  side?: TooltipProps["placement"];
  /** Show `tooltip` on an enabled item too, on hover and on keyboard focus; by default only a disabled item shows it. */
  showTooltipWhenEnabled?: boolean;
}

export function MenuItem({
  tooltip,
  side,
  showTooltipWhenEnabled,
  children,
  className,
  textValue,
  ...props
}: MenuItemProps) {
  if (tooltip !== undefined) {
    return (
      <MenuItemWithTooltip
        tooltip={tooltip}
        side={side}
        showTooltipWhenEnabled={showTooltipWhenEnabled}
        className={className}
        textValue={textValue ?? (typeof children === "string" ? children : undefined)}
        {...props}
      >
        {children}
      </MenuItemWithTooltip>
    );
  }

  const variant = React.use(MenuVariantContext);

  return (
    <AriaMenuItem
      textValue={textValue ?? (typeof children === "string" ? children : undefined)}
      className={composeAriaClassName(className, menuItemStyles({ variant }))}
      {...props}
    >
      {(renderProps) => (
        <>
          {typeof children === "function" ? children(renderProps) : children}
          {renderProps.isSelected && <CheckIcon className="ml-auto" />}
          {renderProps.hasSubmenu && <ChevronRightIcon className="ml-auto" />}
        </>
      )}
    </AriaMenuItem>
  );
}

export interface MenuSeparatorProps extends AriaSeparatorProps {}

export function MenuSeparator({ className, ...props }: MenuSeparatorProps) {
  return <AriaSeparator className={cn("-mx-1 my-1 h-px bg-border-strong", className)} {...props} />;
}

export interface MenuSectionProps<T> extends AriaMenuSectionProps<T> {
  title?: React.ReactNode;
}
export function MenuSection<T extends object>({
  className,
  title,
  children,
  ...props
}: MenuSectionProps<T>) {
  return (
    <AriaMenuSection className={cn("flex flex-col", className)} {...props}>
      {title && <AriaHeader className="mb-0.5 px-1 text-subtle/80 text-xs">{title}</AriaHeader>}
      <Collection items={props.items}>{children}</Collection>
    </AriaMenuSection>
  );
}

interface MenuItemWithTooltipProps extends MenuItemProps {}

function MenuItemWithTooltip({
  tooltip,
  side = "left",
  showTooltipWhenEnabled,
  isDisabled,
  className,
  children,
  ...props
}: MenuItemWithTooltipProps) {
  const [isHoverOpen, setIsHoverOpen] = React.useState(false);

  return (
    <MenuItem
      isDisabled={isDisabled}
      className={composeAriaClassName(className, "data-disabled:pointer-events-auto")}
      {...props}
    >
      {(renderProps) => (
        <>
          <Tooltip
            message={isDisabled || showTooltipWhenEnabled ? tooltip : undefined}
            placement={side}
            className="z-100001"
            nonInteractiveTrigger
            // Focus-visible, not focused: react-aria focuses an item on hover, which would skip the hover delay.
            isOpen={showTooltipWhenEnabled ? isHoverOpen || renderProps.isFocusVisible : undefined}
            onOpenChange={showTooltipWhenEnabled ? setIsHoverOpen : undefined}
          >
            <span className="flex w-full items-center gap-[inherit]">
              {typeof children === "function" ? children(renderProps) : children}
            </span>
          </Tooltip>
          {showTooltipWhenEnabled && (
            // Hidden rather than visually hidden, so the text is read as the description and not appended to the item's name.
            <Text slot="description" hidden>
              {tooltip}
            </Text>
          )}
        </>
      )}
    </MenuItem>
  );
}
