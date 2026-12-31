import { toast } from "react-toastify";

import { Col } from "@/shared/components/container";
import { ModalDanger } from "@/shared/components/modals/modal-danger";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { pluralize } from "@/shared/utils/string";

import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { PendingMergeList } from "@/entities/repository/ui/pending-merge-list";
import { useAbandonRepositoryPushMutation } from "@/entities/repository/ui/queries/abandon-repository-push.mutation";
import { useGetRepositoryPushState } from "@/entities/repository/ui/queries/get-repository-push-state.query";
import { useToastTaskStarted } from "@/entities/tasks/ui/toast-task-started";

interface AbandonRepositoryPushModalProps {
  repositoryId: string;
  isOpen: boolean;
  onOpenChange: (isOpen: boolean) => void;
}

export function AbandonRepositoryPushModal({
  repositoryId,
  isOpen,
  onOpenChange,
}: AbandonRepositoryPushModalProps) {
  const toastTaskStarted = useToastTaskStarted();

  const { data: pushState } = useGetRepositoryPushState({ repositoryId });
  const defaultBranch = useDefaultBranch();
  const pendingMerges = pushState?.pendingMerges ?? [];
  const { mutate: abandonRepositoryPush, isPending } = useAbandonRepositoryPushMutation({
    onSuccess: (result) => {
      toastTaskStarted("Started abandoning the pending pushes.", result.taskId);
    },
    onError: (error) => {
      toast(
        <Alert
          type={ALERT_TYPES.ERROR}
          message={`Error abandoning the pending pushes: ${error.message}`}
        />
      );
    },
    // After a refusal the list shown is out of date, so the user reopens the modal to read the new one.
    onSettled: () => onOpenChange(false),
  });

  return (
    <ModalDanger
      title="Abandon pending push"
      className="w-lg"
      description={
        <Col className="gap-3">
          <p className="text-foreground">
            {pluralize(pendingMerges.length, "merge")} won't be pushed to the remote
          </p>
          <div className="max-h-60 overflow-y-auto rounded-md border bg-content-muted px-3 py-2">
            <PendingMergeList merges={pendingMerges} />
          </div>
          <ul className="flex flex-col gap-1 text-xs">
            <li>The remote stays as it is, and no branch is deleted</li>
            <li>
              Objects from these merges stay on {defaultBranch?.name ?? "the default branch"} until
              you reimport the current commit
            </li>
          </ul>
        </Col>
      }
      confirmLabel="Abandon"
      isOpen={isOpen}
      onOpenChange={onOpenChange}
      isLoading={isPending}
      // The version names the list shown, so the backend refuses to abandon if the pending merges changed since.
      onConfirm={() =>
        pushState && abandonRepositoryPush({ repositoryId, queueVersion: pushState.queueVersion })
      }
    />
  );
}
