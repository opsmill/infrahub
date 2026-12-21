import { Button, Card, Checkbox, Tooltip } from "@infrahub/ui";
import { useState } from "react";
import { toast } from "react-toastify";

import type { CoreThreadCommentCreateInput } from "@/shared/api/graphql/generated/types";
import { getRelationshipOnePayload } from "@/shared/api/graphql/relationship-payload";
import { queryClient } from "@/shared/api/rest/client";
import { ModalConfirm } from "@/shared/components/modals/modal-confirm";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { getThreadTitle } from "@/entities/diff/ui/diff-utils";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import { useGetObjectPermissions } from "@/entities/permission/ui/queries/get-object-permissions.query";
import { PROPOSED_CHANGES_THREAD_COMMENT_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change-thread";

import { AddComment } from "./add-comment";
import { Comment } from "./comment";

type tThread = {
  thread: any;
  refetch?: Function;
  displayContext?: boolean; // For conversation view only
};

export const Thread = (props: tThread) => {
  const { thread, refetch, displayContext } = props;

  const [isLoading, setIsLoading] = useState(false);
  const [displayAddComment, setDisplayAddComment] = useState(false);
  const [confirmModal, setConfirmModal] = useState(false);
  const [markAsResolved, setMarkAsResolved] = useState(false);
  const createObject = useCreateObjectMutation();
  const updateObject = useUpdateObjectMutation();

  const { isPending, data: permission } = useGetObjectPermissions({
    objectKind: PROPOSED_CHANGES_THREAD_COMMENT_OBJECT,
  });

  const handleSubmit = async ({ comment }: { comment: string }) => {
    setIsLoading(true);

    const newObject = {
      text: {
        value: comment,
      },
      thread: getRelationshipOnePayload({ id: thread.id }),
    } satisfies CoreThreadCommentCreateInput;

    await createObject.mutateAsync(
      {
        objectKind: PROPOSED_CHANGES_THREAD_COMMENT_OBJECT,
        data: newObject,
      },
      {
        onSuccess: async () => {
          if (markAsResolved) {
            // If the resolved checkbox was checked, we need to resolve the thread after the comment
            await handleResolve();
          }

          if (refetch) {
            await refetch();
          }

          queryClient.invalidateQueries({
            predicate: (query) => query.queryKey.includes(thread.id),
          });

          setIsLoading(false);
          setDisplayAddComment(false);
        },
        onError: (error) => {
          console.error("An error occurred while creating the comment: ", error);

          setIsLoading(false);
        },
      }
    );
  };

  const handleResolve = async () => {
    if (!thread.id) {
      return;
    }

    if (displayAddComment && !markAsResolved) {
      setMarkAsResolved(true);
      setConfirmModal(false);
      return;
    }

    setIsLoading(true);

    await updateObject.mutateAsync(
      {
        objectKind: thread.__typename,
        data: {
          id: thread.id,
          resolved: {
            value: true,
          },
        },
      },
      {
        onSuccess: () => {
          if (refetch) {
            refetch();
          }

          if (confirmModal) {
            setConfirmModal(false);
          }

          if (displayAddComment) {
            setDisplayAddComment(false);
          }

          queryClient.invalidateQueries({
            predicate: (query) => query.queryKey.includes(thread.id),
          });

          toast(<Alert type={ALERT_TYPES.SUCCESS} message={"Thread resolved"} />);
          setIsLoading(false);
        },
        onError: (error) => {
          console.error("An error occurred while resolving the thread: ", error);
          setIsLoading(false);
        },
      }
    );
  };

  const comments =
    thread?.comments?.edges?.map((edge: any) => ({
      ...edge.node,
      metadata: edge.node_metadata,
    })) ?? [];

  const isResolved = thread?.resolved?.value;

  const MarkAsResolved = (
    <Checkbox
      isDisabled={isResolved}
      isSelected={isResolved || markAsResolved}
      onChange={() => setConfirmModal(true)}
    >
      {isResolved ? "Resolved" : "Resolve thread"}
    </Checkbox>
  );

  const MarkAsResolvedWithTooltip = (
    <Tooltip message="The resolution will be done after submitting the comment">
      {MarkAsResolved}
    </Tooltip>
  );

  return (
    <Card className="relative gap-2 p-2" data-testid="thread">
      {displayContext && getThreadTitle(thread)}

      {comments.map((comment: any, index: number) => (
        <Comment
          key={index}
          author={comment?.metadata?.created_by?.display_label}
          createdAt={comment?.metadata?.created_at}
          content={comment?.text?.value ?? ""}
          className="border"
        />
      ))}

      {displayAddComment ? (
        <AddComment
          onSubmit={handleSubmit}
          onCancel={() => setDisplayAddComment(false)}
          additionalButtons={MarkAsResolvedWithTooltip}
        />
      ) : (
        <div className="flex justify-between">
          {MarkAsResolved}

          <Button
            variant={"outline"}
            onPress={() => setDisplayAddComment(true)}
            isDisabled={isPending || !permission?.create?.isAllowed}
          >
            Reply
          </Button>
        </div>
      )}

      <ModalConfirm
        title="Confirm"
        description="Are you sure you want to mark this thread as resolved?"
        onConfirm={handleResolve}
        isOpen={confirmModal}
        onOpenChange={setConfirmModal}
        isLoading={isLoading}
      />
    </Card>
  );
};
