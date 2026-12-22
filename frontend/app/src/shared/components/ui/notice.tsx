import { cva, type VariantProps } from "class-variance-authority";
import { CircleAlertIcon, type LucideIcon, TriangleAlertIcon } from "lucide-react";

import { Row, type RowProps } from "@/shared/components/container";
import { classNames } from "@/shared/utils/common";

const noticeVariants = cva("items-start px-3 py-2 text-sm", {
  variants: {
    variant: {
      warning: "border-warning-border bg-warning-surface",
      danger: "border-danger/30 bg-danger-surface",
    },
  },
});

const ICONS = {
  warning: { Icon: TriangleAlertIcon, className: "text-warning" },
  danger: { Icon: CircleAlertIcon, className: "text-danger" },
} as const;

type NoticeVariant = NonNullable<VariantProps<typeof noticeVariants>["variant"]>;

export interface NoticeProps extends RowProps {
  variant: NoticeVariant;
  /** Replaces the icon of the variant; `null` shows no icon. */
  icon?: LucideIcon | null;
}

export function Notice({ variant, icon, className, children, ...props }: NoticeProps) {
  const Icon = icon === undefined ? ICONS[variant].Icon : icon;

  return (
    <Row className={classNames(noticeVariants({ variant }), className)} {...props}>
      {Icon && (
        <Icon
          className={classNames("mt-0.5 size-4 shrink-0", ICONS[variant].className)}
          aria-hidden="true"
        />
      )}
      {children}
    </Row>
  );
}
