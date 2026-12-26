import { BranchStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { Badge, type BadgeProps } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

const pillStyle = "rounded-full font-normal";

const REBASE_LABELS = {
  [BranchStatus.NEED_REBASE]: "Rebase needed",
  [BranchStatus.NEED_UPGRADE_REBASE]: "Rebase needed (upgrade)",
};

interface BranchStatusBadgeProps extends BadgeProps {
  status: BranchStatus;
  /** Whether to show the badge for OPEN status. Default: false */
  showOpen?: boolean;
  /** Whether to show an icon with a tooltip instead of the text of the rebase statuses. Default: false */
  compact?: boolean;
}

export function BranchStatusBadge({
  status,
  className,
  showOpen = false,
  compact = false,
  ...props
}: BranchStatusBadgeProps) {
  switch (status) {
    case BranchStatus.OPEN: {
      if (!showOpen) return null;
      return (
        <Badge className={classNames(pillStyle, className)} variant="green" {...props}>
          Open
        </Badge>
      );
    }
    case BranchStatus.NEED_REBASE:
    case BranchStatus.NEED_UPGRADE_REBASE: {
      const label = REBASE_LABELS[status];
      if (compact) {
        return (
          <Badge
            className={classNames(pillStyle, className)}
            variant="yellow"
            role="img"
            aria-label={label}
            title={label}
            {...props}
          >
            <Icon icon="mdi:counterclockwise-arrows" />
          </Badge>
        );
      }
      return (
        <Badge className={classNames(pillStyle, className)} variant="yellow" {...props}>
          {label}
        </Badge>
      );
    }
    case BranchStatus.DELETING: {
      return (
        <Badge className={classNames(pillStyle, className)} variant="red" {...props}>
          Deleting
        </Badge>
      );
    }
    case BranchStatus.MERGED: {
      return (
        <Badge className={classNames(pillStyle, className)} variant="purple" {...props}>
          Merged
        </Badge>
      );
    }
    case BranchStatus.MERGING: {
      return (
        <Badge className={classNames(pillStyle, className)} variant="blue" {...props}>
          Merging
        </Badge>
      );
    }
    case BranchStatus.MERGE_FAILED: {
      return (
        <Badge className={classNames(pillStyle, className)} variant="red" {...props}>
          Merge failed
        </Badge>
      );
    }
    default: {
      return null;
    }
  }
}
