import { toast } from "react-toastify";

import ErrorScreen from "@/shared/components/errors/error-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import ObjectForm, { type ObjectFormProps } from "@/shared/components/form/object-form";
import { getUpdateObjectPayload } from "@/shared/components/form/utils/mutations/object-payload";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { areObjectArraysEqualById } from "@/shared/utils/array";

import type { DynamicFieldData } from "@/entities/nodes/object/ui/object-edit/form-field-types";
import { useGetObjectForEditing } from "@/entities/nodes/object/ui/queries/get-object-for-editing.query";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import { useObjectWriteRestriction } from "@/entities/permission/ui/use-object-write-restriction";
import type { NodeSchema, ProfileSchema } from "@/entities/schema/domain/model/schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface ObjectEditProps {
  objectKind: string;
  objectId: string;
  closeDrawer: () => void;
  onUpdateComplete?: () => void;
  formStructure?: DynamicFieldData[];
  extraRelationshipNames?: string[];
}

export default function ObjectEdit(props: ObjectEditProps) {
  const { schema } = useSchema(props.objectKind);

  if (!schema) {
    return <NoDataFound message={`Schema ${props.objectKind} not found`} />;
  }

  return <ObjectEditForm {...props} schema={schema} />;
}

interface ObjectItemEditFormProps extends ObjectEditProps {
  schema: NodeSchema | ProfileSchema;
}

function ObjectEditForm({
  schema,
  objectKind,
  objectId,
  closeDrawer,
  onUpdateComplete,
  extraRelationshipNames,
}: ObjectItemEditFormProps) {
  const { isFetchedAfterMount, error, data } = useGetObjectForEditing({
    schema,
    objectKind,
    objectId,
    extraRelationshipNames,
  });

  const updateObject = useUpdateObjectMutation();
  const { reason: restriction } = useObjectWriteRestriction();
  if (restriction) return <p className="p-4">{restriction}</p>;

  if (error) {
    return <ErrorScreen message="Something went wrong when fetching the object details." />;
  }

  // The form saves complete lists, so older ones would remove what another user added.
  if (!isFetchedAfterMount) {
    return <LoadingIndicator className="p-4" />;
  }

  if (!data) {
    return <NoDataFound message="No details found." />;
  }

  const objectDetailsData = data.objectDetails;
  const objectProfiles = data.profiles;

  const onSubmit: ObjectFormProps["onSubmit"] = async ({
    submittedValues,
    initialValues,
    objectLineageMetadata,
    targetLineageMetadata,
    profiles,
  }) => {
    const updatedObject = getUpdateObjectPayload({
      objectSchema: schema,
      initialValues,
      submittedValues,
      objectLineageMetadata,
      metadataPermissions: data.metadataPermissions,
      targetLineageMetadata,
    });
    const isObjectUpdated = Object.keys(updatedObject).length > 0;

    const areProfilesUpdated = !!profiles && !areObjectArraysEqualById(profiles, objectProfiles);

    if (isObjectUpdated || areProfilesUpdated) {
      const profileIds = profiles?.map((profile) => profile.id);

      await updateObject.mutateAsync(
        {
          objectKind: schema?.kind as string,
          data: {
            id: objectId,
            ...updatedObject,
          },
          ...(areProfilesUpdated ? { profileIds } : {}),
        },
        {
          onSuccess: async () => {
            toast(<Alert type={ALERT_TYPES.SUCCESS} message={`${schema?.name} updated`} />, {
              toastId: "alert-success-updated",
            });

            if (onUpdateComplete) await onUpdateComplete();
          },
          onError: (error) => {
            console.error("Something went wrong while updating the object:", error);
          },
        }
      );
    }
  };

  return (
    <ObjectForm
      onCancel={closeDrawer}
      onSubmit={onSubmit}
      onSuccess={onUpdateComplete}
      kind={objectKind}
      currentObject={objectDetailsData}
      currentObjectLineageMetadata={data.objectLineageMetadata}
      currentTargetLineageMetadata={data.targetLineageMetadata}
      metadataPermissions={data.metadataPermissions}
      profilesDecision={data.profilesDecision}
      currentProfiles={objectProfiles}
      isUpdate
    />
  );
}
