import { useAtomValue } from "jotai";
import { useQueryState } from "nuqs";
import { useEffect } from "react";

import { DateDisplay } from "@/shared/components/display/date-display";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { QSP } from "@/shared/config/qsp";

import { useBranchExists } from "@/entities/branches/ui/hooks/use-branch-exists";
import type { DiffTreeNode } from "@/entities/diff/domain/model/diff-lineage-metadata";
import { DIFF_STATUS } from "@/entities/diff/domain/model/diff-node";
import type { GetDiffSummaryParams } from "@/entities/diff/domain/use-cases/get-diff-summary";
import {
  DiffBranchNotFound,
  isBranchNotFoundError,
} from "@/entities/diff/ui/diff-branch-not-found";
import { DiffComputing } from "@/entities/diff/ui/diff-computing";
import { DiffEmpty } from "@/entities/diff/ui/diff-empty";
import { DiffNoFound } from "@/entities/diff/ui/diff-no-found";
import { DiffRebaseButton } from "@/entities/diff/ui/diff-rebase-button";
import { DiffRefreshButton } from "@/entities/diff/ui/diff-refresh-button";
import DiffTree from "@/entities/diff/ui/diff-tree";
import { DiffNode } from "@/entities/diff/ui/node-diff/node";
import { buildFilters } from "@/entities/diff/ui/node-diff/utils";
import { useDiffTreeInfiniteQuery } from "@/entities/diff/ui/queries/get-diff-tree.query";
import { MERGE_STATE } from "@/entities/proposed-changes/domain/model/proposed-change-state";
import { proposedChangedState } from "@/entities/proposed-changes/stores/proposedChanges.atom";
import { DiffFilter } from "@/entities/proposed-changes/ui/diff-filter";

import { ShowConflictPickerContext } from "./conflict";

type NodeDiffProps = GetDiffSummaryParams;

export const NodeDiff = ({ branch, filters }: NodeDiffProps) => {
  const [qspStatus] = useQueryState(QSP.STATUS);
  const proposedChangesDetails = useAtomValue(proposedChangedState);

  // When branch prop is provided, we're in branch diff view - use only the branch prop
  // When no branch prop, we're in proposed change view - use source_branch from proposedChangesDetails
  const branchName: string = branch || proposedChangesDetails?.source_branch?.value || "";
  const isMerged = proposedChangesDetails?.state?.value === MERGE_STATE;
  const branchExists = useBranchExists(branchName);

  // Get filters merged with status filter
  const finalFilters = buildFilters(filters, qspStatus);

  const { data, isPending, error, hasNextPage, fetchNextPage, isFetchingNextPage } =
    useDiffTreeInfiniteQuery({
      branchName,
      filters: finalFilters,
      // Only include proposedChangeId when in proposed change view (no branch prop passed)
      proposedChangeId: branch ? undefined : proposedChangesDetails?.id,
    });

  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage) {
      fetchNextPage();
    }
  }, [fetchNextPage, hasNextPage, isFetchingNextPage]);

  if (isPending) {
    return <LoadingIndicator className="p-4" />;
  }

  if (error) {
    if (isBranchNotFoundError(error)) {
      return <DiffBranchNotFound branchName={branchName} />;
    }
    return <ErrorScreen message={error?.message} className="m-auto max-w-lg" />;
  }

  const firstPageNodes = data.pages[0];

  // When a proposed change is created, there is also a job that compute the diff that is triggered.
  // If DiffTree is null, it means that diff is still being computed.
  if (!firstPageNodes) {
    return (
      <DiffComputing
        sourceBranch={branchName}
        destinationBranch={proposedChangesDetails?.destination_branch?.value ?? ""}
        hideActions={isMerged}
      />
    );
  }

  if (!qspStatus && firstPageNodes.nodes?.length === 0) {
    return (
      <DiffEmpty
        branchName={branchName}
        lastRefreshedAt={firstPageNodes.to_time}
        branchExists={branchExists}
        hideActions={isMerged}
      />
    );
  }

  // UNCHANGED nodes are kept: the backend returns them (include_parents) so the tree
  // can nest changed nodes under their unchanged parents as hierarchy context.
  // Pages re-ship ancestors, so dedupe by uuid (duplicates crash the tree
  // collection), preferring a node's changed entry over an UNCHANGED placeholder.
  const nodesByUuid = new Map<string, DiffTreeNode>();
  for (const diffNode of data.pages.flatMap((page) => page?.nodes ?? [])) {
    if (!diffNode) continue;
    const existing = nodesByUuid.get(diffNode.uuid);
    if (
      !existing ||
      (existing.status === DIFF_STATUS.UNCHANGED && diffNode.status !== DIFF_STATUS.UNCHANGED)
    ) {
      nodesByUuid.set(diffNode.uuid, diffNode);
    }
  }
  const allNodes = [...nodesByUuid.values()];

  // The CONFLICT filter is client-side only (buildFilters excludes it from the backend
  // status filter) and contains_conflict never propagates to ancestor nodes, so the
  // tree keeps conflicted nodes plus their ancestor chains as hierarchy context
  const nodes =
    qspStatus === DIFF_STATUS.CONFLICT ? keepConflictNodesWithAncestors(allNodes) : allNodes;

  const changedNodes = nodes.filter(
    (node) =>
      node.status !== DIFF_STATUS.UNCHANGED &&
      (qspStatus !== DIFF_STATUS.CONFLICT || node.contains_conflict)
  );

  return (
    <div className="flex h-page-body-tabs flex-col overflow-hidden">
      <header className="flex items-center gap-2 border-b px-4 py-2">
        <DiffFilter
          branch={branchName}
          filters={filters}
          proposedChangeId={branch ? undefined : proposedChangesDetails?.id}
        />
        <span className="ml-auto inline-flex gap-1 text-xs">
          Updated <DateDisplay date={firstPageNodes?.to_time} />
        </span>
        {branchExists && !isMerged && (
          <>
            <DiffRefreshButton size="sm" variant="primary" branchName={branchName} />
            <DiffRebaseButton branchName={branchName} />
          </>
        )}
      </header>

      <div className="grid grow grid-cols-4 overflow-hidden">
        <nav className="col-span-1 overflow-auto border-r p-4">
          <DiffTree nodes={nodes} className="w-full" />
        </nav>

        <main className="col-start-2 col-end-5 space-y-4 overflow-auto bg-background p-4">
          <ShowConflictPickerContext value={!branch}>
            {changedNodes.length ? (
              changedNodes.map((node) => (
                <DiffNode
                  key={node.uuid}
                  node={node}
                  sourceBranch={firstPageNodes?.base_branch}
                  destinationBranch={firstPageNodes?.diff_branch}
                />
              ))
            ) : (
              <DiffNoFound diffStatus={qspStatus as string} />
            )}
          </ShowConflictPickerContext>
        </main>
      </div>
    </div>
  );
};

function keepConflictNodesWithAncestors(nodes: Array<DiffTreeNode>): Array<DiffTreeNode> {
  const nodesByUuid = new Map(nodes.map((node) => [node.uuid, node]));
  const keptUuids = new Set<string>();

  const markNodeAndAncestors = (node?: DiffTreeNode) => {
    if (!node || keptUuids.has(node.uuid)) return;
    keptUuids.add(node.uuid);
    if (node.parent) markNodeAndAncestors(nodesByUuid.get(node.parent.uuid));
  };

  for (const node of nodes) {
    if (node.contains_conflict) markNodeAndAncestors(node);
  }

  return nodes.filter((node) => keptUuids.has(node.uuid));
}
