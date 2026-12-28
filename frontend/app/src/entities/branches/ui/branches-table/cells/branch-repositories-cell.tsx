import { Spinner, Tooltip } from "@infrahub/ui";
import { FolderGitIcon } from "lucide-react";
import { Link } from "react-router";

import { Col, Row } from "@/shared/components/container";
import { TableCell } from "@/shared/components/table/table-cell";
import { LinkPill } from "@/shared/components/ui/link-pill";
import { classNames } from "@/shared/utils/common";

import type { FailedRepository } from "@/entities/branch-git-status/domain/model/branch-git-status";
import {
  formatFailedRepositoryCount,
  formatFailedRepositoryReasons,
  formatRepositoryState,
  getRepositoryNoun,
} from "@/entities/branch-git-status/domain/rules/format-branch-git-status";
import type { BranchTableRow } from "@/entities/branches/ui/branches-table/branch-table-row";
import { useBranchUrls } from "@/entities/branches/ui/routing/branch-urls";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";

interface BranchRepositoriesCellProps {
  branch: BranchTableRow;
}

export function BranchRepositoriesCell({ branch }: BranchRepositoriesCellProps) {
  return (
    <TableCell className="h-auto min-h-14" data-testid={`branch-repositories-cell-${branch.name}`}>
      <BranchRepositoriesCellContent branch={branch} />
    </TableCell>
  );
}

interface RepositoriesLoadingProps {
  label?: string;
}

function RepositoriesLoading({ label = "Loading repositories" }: RepositoriesLoadingProps) {
  // Every row loads at once, so a live status region per row would announce the same thing many times.
  return (
    <>
      <Spinner aria-hidden />
      <span className="sr-only">{label}</span>
    </>
  );
}

interface TextWithReasonProps {
  text: string;
  reason: string;
  className?: string;
}

function TextWithReason({ text, reason, className }: TextWithReasonProps) {
  return (
    <>
      <Tooltip message={reason} nonInteractiveTrigger>
        <span className={classNames("text-foreground-muted", className)}>{text}</span>
      </Tooltip>
      <span className="sr-only">{reason}</span>
    </>
  );
}

function FailedRepositoriesNotice({ failed }: { failed: readonly FailedRepository[] }) {
  return (
    <TextWithReason
      text={formatFailedRepositoryCount(failed.length)}
      reason={formatFailedRepositoryReasons(failed)}
      className="text-xs"
    />
  );
}

function BranchRepositoriesCellContent({ branch }: BranchRepositoriesCellProps) {
  const objectUrls = useObjectUrls();
  const branchUrls = useBranchUrls();

  const { gitStatus } = branch;

  if (gitStatus.status === "pending") return <RepositoriesLoading />;

  if (gitStatus.status === "denied") {
    return <span className="text-foreground-muted">No permission</span>;
  }

  if (gitStatus.status === "error") {
    return <TextWithReason text="Could not load repositories" reason={gitStatus.message} />;
  }

  const failed = gitStatus.unloaded.filter(
    (repository): repository is FailedRepository => repository.status !== "pending"
  );
  const isLoadingMore = gitStatus.unloaded.some(({ status }) => status === "pending");
  const [first, ...others] = gitStatus.repositories;

  if (!first) {
    if (isLoadingMore) return <RepositoriesLoading />;
    if (failed.length > 0) return <FailedRepositoriesNotice failed={failed} />;
    return (
      <span className="text-foreground-muted">
        {branch.sync_with_git ? "No repositories" : "Not synced with Git"}
      </span>
    );
  }

  const { repository } = first;
  const href = objectUrls.details(repository.kind, repository.id, { branch: branch.name });
  const moreLabel = `+${others.length} more ${getRepositoryNoun(others.length)} on ${branch.name}`;

  return (
    <Col className="items-start gap-1">
      <Row className="flex-wrap">
        <Tooltip message={formatRepositoryState(first)}>
          <LinkPill href={href} className="max-w-40">
            <FolderGitIcon className="shrink-0 text-accent" aria-hidden />
            <span className="truncate">{repository.name}</span>
          </LinkPill>
        </Tooltip>

        {others.length > 0 && (
          <Link
            to={branchUrls.details(branch.name)}
            aria-label={moreLabel}
            className="shrink-0 text-sm whitespace-nowrap text-foreground-muted hover:underline"
          >
            +{others.length} more
          </Link>
        )}

        {isLoadingMore && <RepositoriesLoading label="Loading more repositories" />}
      </Row>

      {failed.length > 0 && <FailedRepositoriesNotice failed={failed} />}
    </Col>
  );
}
