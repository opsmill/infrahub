import { Button, Modal } from "@infrahub/ui";
import { useState } from "react";
import { Heading } from "react-aria-components";

import { Radio, RadioGroup } from "@/shared/components/aria/radio-group";
import { Col, Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { ModalDanger } from "@/shared/components/modals/modal-danger";
import { classNames } from "@/shared/utils/common";

import type { BranchToDelete } from "@/entities/branches/domain/model/branch-deletion";
import { useDeleteBranchesMutation } from "@/entities/branches/ui/queries/delete-branches.mutation";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { REPOSITORY_KIND } from "@/entities/repository/domain/model/repository";

export const DELETE_BRANCH_SCOPE = {
  LOCAL: "local",
  LOCAL_AND_REMOTE: "local-and-remote",
} as const;

export type DeleteBranchScope = (typeof DELETE_BRANCH_SCOPE)[keyof typeof DELETE_BRANCH_SCOPE];

interface BranchSummary {
  name: string;
  sync_with_git?: boolean | null;
}

interface ModalDeleteBranchProps {
  isOpen: boolean;
  onOpenChange: (isOpen: boolean) => void;
  branches: BranchSummary[];
  onDelete: (scope: DeleteBranchScope) => void | Promise<void>;
  isLoading?: boolean;
}

function buildDescription(branches: BranchSummary[]) {
  if (branches.length === 1) {
    return (
      <>
        Are you sure you want to remove the branch
        <br /> <b>`{branches[0]?.name}`</b>?
      </>
    );
  }

  return (
    <>
      Are you sure you want to remove {branches.length} branches?
      <br />
      <b>{branches.map((b) => b.name).join(", ")}</b>
    </>
  );
}

export function ModalDeleteBranch({
  isOpen,
  onOpenChange,
  branches,
  onDelete,
  isLoading,
}: ModalDeleteBranchProps) {
  const [scope, setScope] = useState<DeleteBranchScope>(DELETE_BRANCH_SCOPE.LOCAL);

  // Deleting the remote Git branch is chosen each time the dialog opens, never carried over.
  if (!isOpen && scope !== DELETE_BRANCH_SCOPE.LOCAL) {
    setScope(DELETE_BRANCH_SCOPE.LOCAL);
  }

  const { data: repositoryCount, isLoading: isLoadingRepoCount } = useObjectsCount({
    objectKind: REPOSITORY_KIND,
  });

  const hasSyncedBranches = branches.some((b) => b.sync_with_git);
  const showScopeChoice = hasSyncedBranches && repositoryCount !== undefined && repositoryCount > 0;
  const description = buildDescription(branches);

  if (!showScopeChoice && !(hasSyncedBranches && isLoadingRepoCount)) {
    return (
      <ModalDanger
        title="Delete"
        description={description}
        onConfirm={() => onDelete(DELETE_BRANCH_SCOPE.LOCAL)}
        isOpen={isOpen}
        onOpenChange={onOpenChange}
        isLoading={isLoading}
      />
    );
  }

  return (
    <Modal
      isDismissable={!isLoading}
      isOpen={isOpen}
      onOpenChange={onOpenChange}
      data-testid="modal-delete"
    >
      <Col className="gap-4 p-3">
        <Heading slot="title" className="flex items-center gap-2 p-1 font-semibold">
          <div className="flex size-8 shrink-0 items-center justify-center rounded-full bg-danger-surface">
            <Icon icon="mdi:warning-outline" className="text-danger" />
          </div>
          Delete
        </Heading>

        <p className="px-8 text-sm text-foreground-muted">{description}</p>

        <RadioGroup
          value={scope}
          onChange={(value) => setScope(value as DeleteBranchScope)}
          className="px-8"
          aria-label="Deletion scope"
        >
          <Radio
            value={DELETE_BRANCH_SCOPE.LOCAL}
            className={classNames(
              "rounded-lg border p-3",
              scope === DELETE_BRANCH_SCOPE.LOCAL ? "border-custom-blue-600" : "border-border"
            )}
          >
            <div>
              <div className="text-sm font-medium">Local only</div>
              <div className="text-xs text-foreground-muted">
                Remove the branch from Infrahub. The remote Git repository will not be affected.
              </div>
            </div>
          </Radio>
          <Radio
            value={DELETE_BRANCH_SCOPE.LOCAL_AND_REMOTE}
            className={classNames(
              "rounded-lg border p-3",
              scope === DELETE_BRANCH_SCOPE.LOCAL_AND_REMOTE
                ? "border-custom-blue-600"
                : "border-border"
            )}
          >
            <div>
              <div className="text-sm font-medium">Local and remote</div>
              <div className="text-xs text-foreground-muted">
                Remove the branch from Infrahub and delete it from the remote Git repository.
              </div>
            </div>
          </Radio>
        </RadioGroup>
      </Col>

      <Row className="justify-end bg-content-muted p-3">
        <Button variant="outline" onPress={() => onOpenChange(false)} isDisabled={isLoading}>
          Cancel
        </Button>
        <Button
          variant="danger"
          onPress={() => onDelete(scope)}
          isPending={isLoading || isLoadingRepoCount}
          isDisabled={isLoading || isLoadingRepoCount}
          data-testid="modal-delete-confirm"
        >
          Delete
        </Button>
      </Row>
    </Modal>
  );
}

export function useDeleteBranchDialog(branch: BranchSummary & BranchToDelete) {
  const [isOpen, setOpen] = useState(false);
  const { mutate, isPending } = useDeleteBranchesMutation();

  const dialogProps: ModalDeleteBranchProps = {
    branches: [branch],
    isOpen,
    onOpenChange: setOpen,
    isLoading: isPending,
    onDelete: (scope) => {
      mutate(
        { branches: [branch], deleteFromGit: scope === DELETE_BRANCH_SCOPE.LOCAL_AND_REMOTE },
        { onSettled: () => setOpen(false) }
      );
    },
  };

  return { open: () => setOpen(true), isPending, dialogProps };
}
