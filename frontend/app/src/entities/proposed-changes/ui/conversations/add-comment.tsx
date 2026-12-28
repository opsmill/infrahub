import { Button, LinkButton } from "@infrahub/ui";
import type React from "react";
import { useLocation } from "react-router";

import { Row } from "@/shared/components/container";
import TextareaField from "@/shared/components/form/fields/textarea.field";
import { isRequired } from "@/shared/components/form/utils/validation";
import { Form, type FormRef, FormSubmit } from "@/shared/components/ui/form";

import { useAuth } from "@/entities/authentication/ui/auth-provider";

interface CommentFormData {
  comment: string;
}

interface AddCommentProps {
  ref?: React.Ref<FormRef>;
  onSubmit: ({ comment }: CommentFormData) => Promise<void>;
  onCancel?: () => void;
  additionalButtons?: React.ReactElement;
}

export const AddComment = ({ ref, onSubmit, onCancel }: AddCommentProps) => {
  const location = useLocation();

  const { isAuthenticated } = useAuth();

  if (isAuthenticated) {
    return (
      <Form
        ref={ref}
        onSubmit={async ({ comment }) => {
          const commentFormData: CommentFormData = {
            comment: comment.value as string,
          };
          await onSubmit(commentFormData);
        }}
      >
        <TextareaField
          name="comment"
          label="Add a comment"
          placeholder="Add your comment here..."
          rules={{
            validate: {
              required: isRequired,
            },
          }}
        />

        <Row className="justify-end">
          {onCancel && (
            <Button variant="outline" onPress={onCancel}>
              Cancel
            </Button>
          )}
          <FormSubmit>Comment</FormSubmit>
        </Row>
      </Form>
    );
  }

  return (
    <div>
      <LinkButton
        size="sm"
        variant="primary"
        href="/login"
        routerOptions={{ state: { from: location } }}
      >
        Login
      </LinkButton>{" "}
      to be able to add a comment.
    </div>
  );
};
