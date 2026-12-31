import { ListBoxItem, type ListBoxItemProps } from "react-aria-components";

import { focusVisibleStyle } from "@/shared/components/aria/style-rac";
import { Col, Row } from "@/shared/components/container";
import { DateDisplay } from "@/shared/components/display/date-display";
import { classNames } from "@/shared/utils/common";

import type { BranchListItem as BranchListItemType } from "@/entities/branches/domain/model/branch";
import { BranchDefaultBadge } from "@/entities/branches/ui/branch-list-item/branch-default-badge";
import { BranchGitSyncBadge } from "@/entities/branches/ui/branch-list-item/branch-git-sync-badge";
import { BranchMetadata } from "@/entities/branches/ui/branch-list-item/branch-metadata";
import { BranchSchemaChangesBadge } from "@/entities/branches/ui/branch-list-item/branch-schema-changes-badge";
import { BranchStatusBadge } from "@/entities/branches/ui/branch-list-item/branch-status-badge";
import { useBranchUrls } from "@/entities/branches/ui/routing/branch-urls";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";

interface BranchListItemProps extends ListBoxItemProps {
  branch: BranchListItemType;
}

export function BranchListItem({ branch, className, ...props }: BranchListItemProps) {
  const branchUrls = useBranchUrls();

  return (
    <ListBoxItem
      textValue={branch.name}
      href={branchUrls.details(branch.name)}
      className={classNames(
        focusVisibleStyle,
        // biome-ignore lint/nursery/noTailwindArbitraryValue: structure: intrinsic track list; the label width itself comes from --detail-label-width
        "grid grid-cols-[minmax(var(--detail-label-width),1fr)_auto_1fr] items-center gap-4 px-6 py-4",
        "border border-transparent not-last:border-b-border",
        "first:rounded-t-lg last:rounded-b-lg",
        "hover:bg-highlight",
        className
      )}
      {...props}
    >
      <Col className="min-w-0 gap-0 text-sm">
        <Row className="shrink-0">
          <span className="truncate font-semibold">{branch.name}</span>

          {branch.is_default ? (
            <BranchDefaultBadge />
          ) : (
            <BranchStatusBadge status={branch.status} />
          )}

          {branch.schema_differs_from_default_branch && <BranchSchemaChangesBadge />}
        </Row>

        <p className="truncate text-xs text-foreground-muted">{branch.description}</p>
      </Col>

      <div className="min-w-8">{branch.sync_with_git && <BranchGitSyncBadge />}</div>

      <div className="grid grid-cols-2 gap-x-4 gap-y-1">
        <BranchMetadata
          label="last rebase"
          value={branch.branched_from && <DateDisplay date={branch.branched_from} hideDefault />}
        />
        <BranchMetadata
          label="created at"
          value={branch.created_at && <DateDisplay date={branch.created_at} hideDefault />}
        />
        <BranchMetadata
          label="last update"
          value={branch.updated_at && <DateDisplay date={branch.updated_at} hideDefault />}
        />
        <BranchMetadata
          label="created by"
          value={branch.created_by && getNodeLabel(branch.created_by)}
        />
      </div>
    </ListBoxItem>
  );
}
