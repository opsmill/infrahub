import { useParams } from "react-router";

import type {
  CoreObjectThreadCreateInput,
  CoreThreadCommentCreateInput,
} from "@/shared/api/graphql/generated/types";
import { getRelationshipOnePayload } from "@/shared/api/graphql/relationship-payload";

import { getThreadLabel } from "@/entities/diff/ui/diff-utils";
import { useGetDiffComments } from "@/entities/diff/ui/queries/get-diff-comments.query";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useDeleteObjectMutation } from "@/entities/nodes/object/ui/queries/delete-object.mutation";
import {
  PROPOSED_CHANGES_OBJECT_THREAD_OBJECT,
  PROPOSED_CHANGES_THREAD_COMMENT_OBJECT,
} from "@/entities/proposed-changes/domain/model/proposed-change-thread";
import { AddComment } from "@/entities/proposed-changes/ui/conversations/add-comment";
import { Thread } from "@/entities/proposed-changes/ui/conversations/thread";

type tDiffComments = {
  path: string;
  refetch?: Function;
};

export const DiffComments = (props: tDiffComments) => {
  const { path, refetch: parentRefetch } = props;

  const { proposedChangeId } = useParams();
  const createObject = useCreateObjectMutation();
  const deleteObject = useDeleteObjectMutation();

  const { isLoading, error, data, refetch } = useGetDiffComments(
    { proposedChangeId: proposedChangeId ?? "", objectPath: path },
    { enabled: !!proposedChangeId }
  );

  const handleRefetch = () => {
    refetch();

    if (parentRefetch) {
      parentRefetch();
    }
  };

  const handleSubmit = async ({ comment }: { comment: string }) => {
    if (!comment) {
      return;
    }

    const label = getThreadLabel(path);

    const newThread = {
      change: getRelationshipOnePayload({ id: proposedChangeId }),
      label: {
        value: label,
      },
      object_path: {
        value: path,
      },
      resolved: {
        value: false,
      },
    } satisfies CoreObjectThreadCreateInput;

    await createObject.mutateAsync(
      {
        objectKind: PROPOSED_CHANGES_OBJECT_THREAD_OBJECT,
        data: newThread,
      },
      {
        onSuccess: async (newThread) => {
          const threadId = newThread.id;

          const newComment = {
            text: {
              value: comment,
            },
            thread: getRelationshipOnePayload({ id: threadId }),
          } satisfies CoreThreadCommentCreateInput;

          await createObject.mutateAsync(
            {
              objectKind: PROPOSED_CHANGES_THREAD_COMMENT_OBJECT,
              data: newComment,
            },
            {
              onSuccess: async () => {
                handleRefetch();
              },
              onError: async (error) => {
                if (threadId) {
                  await deleteObject.mutateAsync({
                    objectKind: PROPOSED_CHANGES_OBJECT_THREAD_OBJECT,
                    objectId: threadId,
                  });
                }

                console.error("An error occurred while creating the comment: ", error);
              },
            }
          );
        },
      }
    );
  };

  const thread = data?.thread;

  if (!proposedChangeId || isLoading || error) {
    return null;
  }

  return thread?.id ? (
    <Thread thread={thread} refetch={handleRefetch} />
  ) : (
    <AddComment onSubmit={handleSubmit} />
  );
};
