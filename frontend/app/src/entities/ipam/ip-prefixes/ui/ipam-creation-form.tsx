import { toast } from "react-toastify";
import * as R from "remeda";

import { NodeForm, type NodeFormProps } from "@/shared/components/form/node-form";
import type { FormFieldValue } from "@/shared/components/form/type";
import { useCurrentFormContext } from "@/shared/components/form/utils/form-context";
import {
  getCreateObjectPayload,
  getPoolAllocationPayload,
} from "@/shared/components/form/utils/mutations/object-payload";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { IP_ADDRESS_GENERIC } from "@/entities/ipam/ip-addresses/domain/model/ip-address";
import { useGetNextIpAddressAvailable } from "@/entities/ipam/ip-addresses/ui/queries/get-next-ip-address-available.query";
import { IP_PREFIX_GENERIC } from "@/entities/ipam/ip-prefixes/domain/model/ip-prefix";
import { useGetNextIpPrefixAvailable } from "@/entities/ipam/ip-prefixes/ui/queries/get-next-ip-prefix-available.query";
import type { NodeAttributeWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { EMPTY_LINEAGE_METADATA_NODES } from "@/entities/nodes/object/domain/model/node-metadata";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";
import { buildAllocateResourceInput } from "@/entities/resource-manager/domain/build-allocate-resource-input";
import { getAllocateMutationNameFromSchema } from "@/entities/resource-manager/domain/rules/get-allocate-mutation-name-from-schema";
import { useAllocateResourceMutation } from "@/entities/resource-manager/ui/queries/allocate-resource.mutation";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";

const METADATA_FROM_POOL_REASON =
  "Owners and sources can't be set when the value comes from a pool";

export interface IpamCreationFormProps extends NodeFormProps {}

function IpamCreationForm(props: IpamCreationFormProps) {
  const allocateResource = useAllocateResourceMutation();
  const createObject = useCreateObjectMutation();
  const { parentData } = useCurrentFormContext();

  const isIpPrefixSchema = isOfKind(IP_PREFIX_GENERIC, props.schema);
  const isIpAddressSchema = isOfKind(IP_ADDRESS_GENERIC, props.schema);

  const ipFieldName = isIpPrefixSchema ? "prefix" : "address";

  const { data: nextIpAddress, isLoading: isIpAddressLoading } = useGetNextIpAddressAvailable(
    { parentPrefixId: parentData?.id },
    // Enable fetching the next available IP address only if:
    // - The current schema is for an IP address
    // - The current object does NOT already have an address set
    { enabled: isIpAddressSchema && !props.currentObject?.address }
  );
  const { data: nextIpPrefix, isLoading: isIpPrefixLoading } = useGetNextIpPrefixAvailable(
    { parentPrefixId: parentData?.id },
    {
      // Enable fetching the next available IP prefix only if:
      // - The current schema is for an IP prefix
      // - The current object does NOT already have a prefix set
      enabled: isIpPrefixSchema && !props.currentObject?.prefix,
    }
  );

  if (parentData && (isIpAddressLoading || isIpPrefixLoading)) {
    return <LoadingIndicator className="mt-4" />;
  }

  const nextIpValue = isIpPrefixSchema ? nextIpPrefix : nextIpAddress;
  const metadataDisabledReason = (values: Record<string, FormFieldValue>) =>
    values[ipFieldName]?.source?.type === "pool" ? METADATA_FROM_POOL_REASON : undefined;

  const onSuccess: NodeFormProps["onSuccess"] = (newNode) => {
    const nodeLabel = getNodeLabel(newNode);
    toast(
      () => (
        <Alert type={ALERT_TYPES.SUCCESS} message={`${props.schema.label} ${nodeLabel} created`} />
      ),
      {
        // Per-node id so two same-kind allocations in quick succession each render their
        // own confirmation. A constant per-kind id makes react-toastify dedupe the second
        // toast while the first is still on screen (autoClose 5s). Matches account-role-form.
        toastId: `alert-success-${props.schema.name}-created-${newNode.id}`,
      }
    );
    props.onSuccess?.(newNode);
  };

  const onError = (error: Error) => {
    console.error("An error occurred while creating the object:", error);
  };

  return (
    <NodeForm
      {...props}
      metadataDisabledReason={metadataDisabledReason}
      currentObject={
        nextIpValue
          ? {
              ...props.currentObject,
              [ipFieldName]: {
                value: nextIpValue,
                is_default: false,
                is_from_profile: false,
                is_visible: true,
                owner: null,
                source: null,
                updated_at: new Date().toISOString(),
                updated_by: null,
                ownership: null,
                sources: EMPTY_LINEAGE_METADATA_NODES,
                permissions: null,
              } satisfies NodeAttributeWithMetadata,
            }
          : props.currentObject
      }
      onSubmit={async ({ submittedValues, initialValues, objectLineageMetadata }) => {
        const fieldDataForIpField = submittedValues[ipFieldName];
        const allocateMutationName = getAllocateMutationNameFromSchema(props.schema);

        if (fieldDataForIpField?.source?.type === "pool" && allocateMutationName) {
          // IPAM allocates the IP node from the pool via the dedicated GetResource mutation.
          await allocateResource.mutateAsync(
            {
              poolGetResourceMutationName: allocateMutationName,
              data: buildAllocateResourceInput({
                poolId: fieldDataForIpField.source.id,
                poolKind: fieldDataForIpField.source.kind,
                poolFieldValue: fieldDataForIpField.value,
                nodeData: getPoolAllocationPayload({
                  objectSchema: props.schema,
                  initialValues,
                  submittedValues: R.omit(submittedValues, [ipFieldName]),
                }),
              }),
            },
            {
              onSuccess,
              onError,
            }
          );
        } else {
          await createObject.mutateAsync(
            {
              objectKind: props.schema.kind as string,
              data: getCreateObjectPayload({
                objectSchema: props.schema,
                initialValues,
                submittedValues,
                objectLineageMetadata,
              }),
            },
            {
              onSuccess,
              onError,
            }
          );
        }
      }}
    />
  );
}

export default IpamCreationForm;
