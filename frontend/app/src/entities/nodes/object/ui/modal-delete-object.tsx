import { toast } from "react-toastify";

import { ModalDanger } from "@/shared/components/modals/modal-danger";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { usePrepareRedirect } from "@/shared/routing/navigation";

import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { useDeleteObjectMutation } from "@/entities/nodes/object/ui/queries/delete-object.mutation";
import { ACCOUNT_TOKEN_OBJECT } from "@/entities/role-manager/domain/model/account";

interface ModalDeleteObjectProps {
  label?: string | null;
  rowToDelete: any;
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
  onDelete?: () => void;
  redirectTo?: string;
}

export default function ModalDeleteObject({
  label,
  rowToDelete,
  isOpen,
  onOpenChange,
  onDelete,
  redirectTo,
}: ModalDeleteObjectProps) {
  const prepareRedirect = usePrepareRedirect();
  const { mutateAsync, isPending } = useDeleteObjectMutation();

  const objectDisplay =
    (rowToDelete && "__typename" in rowToDelete && "id" in rowToDelete
      ? getNodeLabel(rowToDelete)
      : null) ||
    rowToDelete?.display_label?.value ||
    rowToDelete?.display_label ||
    rowToDelete?.name?.value ||
    rowToDelete?.name;

  const handleDeleteObject = async () => {
    if (!rowToDelete?.id) {
      return;
    }

    const redirect = prepareRedirect();
    await mutateAsync(
      {
        objectKind:
          rowToDelete.__typename === "AccountTokenNode"
            ? ACCOUNT_TOKEN_OBJECT
            : rowToDelete.__typename,
        objectId: rowToDelete?.id,
      },
      {
        onSuccess: async () => {
          if (onDelete) await onDelete();
          if (redirectTo) redirect(redirectTo);

          onOpenChange(false);

          toast(<Alert type={ALERT_TYPES.SUCCESS} message={`Object ${objectDisplay} deleted`} />);
        },
        onError: (error) => {
          console.error("Error while deleting object: ", error);
        },
      }
    );
  };

  return (
    <ModalDanger
      title="Delete"
      description={
        objectDisplay ? (
          <>
            Are you sure you want to remove the <i>{label}</i>
            <b className="ml-2">
              &quot;{objectDisplay}
              &quot;
            </b>
            ?
          </>
        ) : (
          <>
            Are you sure you want to remove this <i>{label}</i>?
          </>
        )
      }
      onConfirm={handleDeleteObject}
      isOpen={isOpen}
      onOpenChange={onOpenChange}
      isLoading={isPending}
    />
  );
}
