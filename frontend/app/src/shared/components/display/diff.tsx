import type { ReactNode } from "react";

import Accordion from "@/shared/components/display/accordion";
import { Icon } from "@/shared/components/display/icon";
import { Badge, type BadgeProps } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";
import { capitalizeFirstLetter } from "@/shared/utils/string";

interface DiffBadgeProps extends BadgeProps {
  hasConflicts?: boolean;
  icon?: string;
}

const BadgeUnchanged = ({
  icon,
  className,
  children,
  hasConflicts = false,
  ...props
}: DiffBadgeProps) => {
  return (
    <Badge
      className={classNames(
        "rounded-full p-1 text-base",
        (children || children === 0) && "gap-1 py-0.5 pr-1.5",
        hasConflicts && "gap-1 border-none p-0 pl-1",
        className
      )}
      {...props}
    >
      <Icon icon={icon ?? "mdi:dot-outline"} className="text-xs" />
      {(children || children === 0) && <span className="font-medium text-xs">{children}</span>}
      {hasConflicts && <BadgeConflict />}
    </Badge>
  );
};

const BadgeAdded = ({ className, ...props }: DiffBadgeProps) => {
  return (
    <BadgeUnchanged
      {...props}
      icon="mdi:plus-circle-outline"
      className={classNames(
        "bg-green-200 text-green-800 dark:bg-green-400/20 dark:text-green-300",
        className
      )}
    />
  );
};

const BadgeRemoved = ({ className, ...props }: DiffBadgeProps) => {
  return (
    <BadgeUnchanged
      {...props}
      icon="mdi:minus-circle-outline"
      className={classNames(
        "bg-red-200 text-red-800 dark:bg-red-400/20 dark:text-red-300",
        className
      )}
    />
  );
};

export const BadgeConflict = ({ className, ...props }: DiffBadgeProps) => {
  return (
    <BadgeUnchanged
      {...props}
      icon="mdi:warning-outline"
      className={classNames(
        "bg-yellow-200 text-yellow-800 dark:bg-yellow-400/20 dark:text-yellow-300",
        className
      )}
    />
  );
};

const BadgeUpdated = ({ className, ...props }: DiffBadgeProps) => {
  return (
    <BadgeUnchanged
      {...props}
      icon="mdi:circle-arrows"
      className={classNames(
        "bg-blue-200 text-blue-800 dark:bg-blue-400/20 dark:text-blue-300",
        className
      )}
    />
  );
};

const diffBadges = {
  ADDED: BadgeAdded,
  UPDATED: BadgeUpdated,
  REMOVED: BadgeRemoved,
  UNCHANGED: BadgeUnchanged,
  CONFLICT: BadgeConflict,
};

export const DiffBadge = ({
  status,
  size = "default",
  children,
  ...props
}: DiffBadgeProps & { status: string; size?: "icon" | "default" }) => {
  const DiffBadgeComp = Object.hasOwn(diffBadges, status)
    ? diffBadges[status as keyof typeof diffBadges]
    : undefined;

  if (!DiffBadgeComp) {
    return null;
  }

  return (
    <DiffBadgeComp {...props}>
      {size !== "icon" && (children ?? capitalizeFirstLetter(status))}
    </DiffBadgeComp>
  );
};

type DiffRowProps = {
  className?: string;
  title: ReactNode;
  left?: ReactNode;
  leftClassName?: string;
  right?: ReactNode;
  rightClassName?: string;
  hasConflicts?: boolean;
  children?: ReactNode;
  iconClassName?: string;
  status?: keyof typeof diffBadges;
};

const DiffDisplay = ({
  hasConflicts,
  title,
  status,
  className,
  left,
  leftClassName,
  right,
  rightClassName,
}: DiffRowProps) => {
  return (
    <div
      className={classNames(
        "relative min-h-9",
        hasConflicts && "bg-yellow-50 dark:bg-yellow-400/10"
      )}
    >
      {hasConflicts && <div className="absolute top-0 bottom-0 left-0 w-0.5 bg-yellow-400" />}

      <div className={classNames("group grid grid-cols-3 pl-8 font-normal text-xs", className)}>
        {title}

        <div className="bg-content">
          <div
            className={classNames("flex h-full items-center bg-content-muted p-2", leftClassName)}
          >
            {left}
          </div>
        </div>

        <div className="bg-content">
          <div
            className={classNames(
              "flex h-full items-center p-2 font-medium",
              status === "ADDED" &&
                "bg-green-100 text-green-900 dark:bg-green-400/15 dark:text-green-300",
              status === "REMOVED" && "bg-danger-surface text-danger",
              status === "UPDATED" &&
                "bg-blue-100 text-blue-900 dark:bg-blue-400/15 dark:text-blue-300",
              rightClassName
            )}
          >
            {right}
          </div>
        </div>
      </div>
    </div>
  );
};

export const DiffRow = ({ children, iconClassName, ...props }: DiffRowProps) => {
  const { hasConflicts } = props;

  if (!children) {
    return <DiffDisplay {...props} />;
  }

  return (
    <div
      className={classNames(
        "relative min-h-9",
        hasConflicts && "bg-yellow-50 dark:bg-yellow-400/10"
      )}
    >
      {hasConflicts && <div className="absolute top-0 bottom-0 left-0 w-0.5 bg-yellow-400" />}

      <Accordion
        defaultOpen={hasConflicts}
        iconClassName={classNames("absolute", iconClassName)}
        hideChevron={!children}
        title={<DiffDisplay {...props} />}
      >
        {children}
      </Accordion>
    </div>
  );
};
