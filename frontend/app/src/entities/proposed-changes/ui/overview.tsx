import { Card, CardContent } from "@infrahub/ui";
import { type HTMLAttributes, useRef } from "react";
import { useParams } from "react-router";

import type {
  CoreChangeThreadCreateInput,
  CoreThreadCommentCreateInput,
} from "@/shared/api/graphql/generated/types";
import { getRelationshipOnePayload } from "@/shared/api/graphql/relationship-payload";
import { queryClient } from "@/shared/api/rest/client";
import type { FormRef } from "@/shared/components/ui/form";
import { classNames } from "@/shared/utils/common";

import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { useDeleteObjectMutation } from "@/entities/nodes/object/ui/queries/delete-object.mutation";
import {
  PROPOSED_CHANGES_CHANGE_THREAD_OBJECT,
  PROPOSED_CHANGES_THREAD_COMMENT_OBJECT,
  PROPOSED_CHANGES_THREAD_OBJECT,
} from "@/entities/proposed-changes/domain/model/proposed-change-thread";
import { AddComment } from "@/entities/proposed-changes/ui/conversations/add-comment";

import { ProposedChangeEvents } from "./proposed-change-events";

export const Overview = ({ className, ...props }: HTMLAttributes<HTMLDivElement>) => {
  const formRef = useRef<FormRef>(null);
  const createObject = useCreateObjectMutation();
  const deleteObject = useDeleteObjectMutation();
  const { proposedChangeId } = useParams();

  const handleSubmit = async ({ comment }: { comment: string }) => {
    if (!comment) return;

    const newThread = {
      change: getRelationshipOnePayload({ id: proposedChangeId }),
      label: {
        value: "Conversation",
      },
      resolved: {
        value: false,
      },
    } satisfies CoreChangeThreadCreateInput;

    await createObject.mutateAsync(
      {
        objectKind: PROPOSED_CHANGES_CHANGE_THREAD_OBJECT,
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
                formRef.current?.reset();

                queryClient.invalidateQueries({
                  predicate: (query) =>
                    query.queryKey.includes(PROPOSED_CHANGES_THREAD_OBJECT) ||
                    query.queryKey.includes("events"),
                });
              },
              onError: async (error) => {
                if (threadId) {
                  await deleteObject.mutateAsync({
                    objectKind: PROPOSED_CHANGES_CHANGE_THREAD_OBJECT,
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

  return (
    <div className={classNames("min-w-87.5 grow space-y-4", className)} {...props}>
      <ProposedChangeEvents />

      <Card>
        <CardContent>
          <AddComment ref={formRef} onSubmit={handleSubmit} />
        </CardContent>
      </Card>
    </div>
  );
};
