import { Button, Sheet, Tooltip } from "@infrahub/ui";
import { useState } from "react";

import { queryClient } from "@/shared/api/rest/client";
import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { ObjectHelpButton } from "@/entities/nodes/object/ui/object-help-button";
import { getNodeDecision } from "@/entities/permission/domain/rules/get-node-decision";
import { useGetObjectPermissions } from "@/entities/permission/ui/queries/get-object-permissions.query";
import { PROPOSED_CHANGE_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change";
import { PROPOSED_CHANGES_EDITABLE_STATE } from "@/entities/proposed-changes/domain/model/proposed-change-state";
import {
  ProposedChangeEditForm,
  type ProposedChangeEditFormProps,
} from "@/entities/proposed-changes/ui/proposed-change-edit-form";
import { useGetProposedChangeDetailsForEditing } from "@/entities/proposed-changes/ui/queries/get-proposed-change-details.query";
import { proposedChangesQueryKeys } from "@/entities/proposed-changes/ui/queries/proposed-changes.query-keys";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export const ProposedChangeEditTrigger = ({
  proposedChangesDetails,
}: {
  proposedChangesDetails: any;
}) => {
  const { schema: proposedChangeSchema } = useSchema(PROPOSED_CHANGE_OBJECT);
  const [showEditDrawer, setShowEditDrawer] = useState(false);

  const { isPending, data: permission } = useGetObjectPermissions({
    objectKind: PROPOSED_CHANGE_OBJECT,
    objectId: proposedChangesDetails?.id,
  });
  const updateDecision = permission && getNodeDecision({ permission, action: "update" });

  return (
    <>
      <Tooltip
        message={!updateDecision?.isAllowed ? (updateDecision?.message ?? undefined) : undefined}
      >
        <Button
          variant="outline"
          size="xs"
          shape="circle"
          isDisabled={
            isPending ||
            !PROPOSED_CHANGES_EDITABLE_STATE.includes(proposedChangesDetails?.state?.value)
          }
          isDisabledAndFocusable={!updateDecision?.isAllowed}
          onPress={() => setShowEditDrawer(true)}
          data-testid="edit-button"
        >
          <Icon icon="mdi:pencil" aria-hidden="true" />
        </Button>
      </Tooltip>

      <Sheet isOpen={showEditDrawer} onOpenChange={setShowEditDrawer}>
        <div className="space-y-2">
          <div className="flex justify-between overflow-hidden">
            <div className="flex grow items-center gap-2 truncate text-sm whitespace-nowrap">
              <span>Proposed changes</span>
              <Icon icon="mdi:chevron-right" />
              <span className="truncate">
                {proposedChangesDetails ? getNodeLabel(proposedChangesDetails) : ""}
              </span>
            </div>

            <ObjectHelpButton
              kind={proposedChangeSchema?.label}
              documentationUrl={proposedChangeSchema?.documentation}
              className="shrink-0"
            />
          </div>

          <div>
            <h3 className="text-lg font-semibold">Edit Proposed change</h3>
          </div>
        </div>
        <ProposedChangeEditor
          proposedChangeId={proposedChangesDetails?.id}
          onSuccess={async () => {
            setShowEditDrawer(false);
            await queryClient.invalidateQueries({ queryKey: proposedChangesQueryKeys.all });
          }}
          onCancel={() => setShowEditDrawer(false)}
        />
      </Sheet>
    </>
  );
};

interface ProposedChangeEditorProps extends Omit<ProposedChangeEditFormProps, "initialData"> {
  proposedChangeId: string;
}

function ProposedChangeEditor({ proposedChangeId, ...formProps }: ProposedChangeEditorProps) {
  const { data, error, isFetchedAfterMount } = useGetProposedChangeDetailsForEditing({
    proposedChangeId,
  });

  // The form saves the complete list of reviewers, so an older list would remove the reviewers that others added.
  if (!isFetchedAfterMount) return <LoadingIndicator className="p-4" />;
  if (error || !data) {
    return <ErrorScreen message="Something went wrong when fetching the proposed change." />;
  }

  const initialData =
    data.proposedChangeData as unknown as ProposedChangeEditFormProps["initialData"];
  return <ProposedChangeEditForm {...formProps} initialData={initialData} />;
}
