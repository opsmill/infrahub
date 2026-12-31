import { useQueryClient } from "@tanstack/react-query";
import { useAtom } from "jotai";
import { useEffect } from "react";
import { Link, Outlet } from "react-router";

import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import Content from "@/shared/components/layout/content";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { Badge } from "@/shared/components/ui/badge";
import { useRequiredParams } from "@/shared/hooks/use-required-params";
import { useTitle } from "@/shared/hooks/useTitle";

import { useBranchUrls } from "@/entities/branches/ui/routing/branch-urls";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { ObjectHelpButton } from "@/entities/nodes/object/ui/object-help-button";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import type { ProposedChangeDetail } from "@/entities/proposed-changes/domain/model/proposed-change";
import { PROPOSED_CHANGE_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change";
import { OPEN_STATE } from "@/entities/proposed-changes/domain/model/proposed-change-state";
import { proposedChangedState } from "@/entities/proposed-changes/stores/proposedChanges.atom";
import { useGetProposedChangeDetails } from "@/entities/proposed-changes/ui/queries/get-proposed-change-details.query";
import type { ProposedChangeOutletContext } from "@/entities/proposed-changes/ui/routing/use-proposed-change-outlet";
import { ProposedChangeTabs } from "@/entities/proposed-changes/ui/tabs/proposed-change-tabs";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

export function Component() {
  const objectUrls = useObjectUrls();
  const branchUrls = useBranchUrls();

  const queryClient = useQueryClient();
  const { proposedChangeId } = useRequiredParams("proposedChangeId");
  const { schema } = useSchema(PROPOSED_CHANGE_OBJECT, { throwIfNotFound: true });
  const [storedProposedChange, setProposedChange] = useAtom(proposedChangedState);

  const { isPending, error, data } = useGetProposedChangeDetails({ proposedChangeId });
  const proposedChangeData = data?.proposedChangeData;
  useTitle(
    `${proposedChangeData ? `${getNodeLabel(proposedChangeData)} - ` : ""}Proposed change - Infrahub`
  );

  useEffect(() => {
    if (proposedChangeData) {
      setProposedChange(proposedChangeData as ProposedChangeDetail);
    }
    return () => setProposedChange(null);
  }, [proposedChangeData, setProposedChange]);

  const atomIsHydrated = storedProposedChange?.id === proposedChangeData?.id;

  if (isPending || !atomIsHydrated) {
    return <LoadingIndicator className="h-full" />;
  }

  if (error || !data) {
    return (
      <Content.Card>
        <Content.CardTitle
          title="Proposed changes"
          reload={() => {
            queryClient.invalidateQueries({
              predicate: (query) => query.queryKey.includes(proposedChangeId),
            });
          }}
          isReloadLoading={isPending}
          end={
            <ObjectHelpButton
              documentationUrl={schema.documentation}
              kind={PROPOSED_CHANGE_OBJECT}
              className="ml-auto"
            />
          }
        />

        {error ? (
          <ErrorScreen message={error.message} />
        ) : (
          <NoDataFound message="No proposed changes found." />
        )}
      </Content.Card>
    );
  }

  const { proposedChangeData: pc, metadata } = data;

  if (!pc.source_branch?.value || !pc.destination_branch?.value) {
    return (
      <Content.Card>
        <Content.CardTitle title={getNodeLabel(pc)} />
        <NoDataFound message="Proposed change is missing a source or destination branch." />
      </Content.Card>
    );
  }

  const sourceBranchValue = pc.source_branch.value;
  const destinationBranchValue = pc.destination_branch.value;

  return (
    <Content.Card>
      <Content.CardTitle
        title={getNodeLabel(pc)}
        description={
          <div className="inline-flex items-center gap-1 text-xs">
            {metadata?.created_by ? (
              <Link
                to={objectUrls.details(metadata.created_by.__typename, metadata.created_by.id)}
                className="text-custom-blue-green font-semibold"
              >
                {getNodeLabel(metadata.created_by)}
              </Link>
            ) : null}
            wants to merge
            <Link to={branchUrls.details(sourceBranchValue)}>
              <Badge variant="blue">
                <Icon icon="mdi:layers-triple" className="mr-1" />
                {sourceBranchValue}
              </Badge>
            </Link>
            into
            <Link to={branchUrls.details(destinationBranchValue)}>
              <Badge variant="green" className="items-center">
                <Icon icon="mdi:layers-triple" className="mr-1" />
                {destinationBranchValue}
              </Badge>
            </Link>
          </div>
        }
        reload={() => {
          queryClient.invalidateQueries({
            queryKey: schemaChangesQueryKeys.branch(sourceBranchValue),
          });
          queryClient.invalidateQueries({
            predicate: (query) => query.queryKey.includes(proposedChangeId),
          });
        }}
        isReloadLoading={isPending}
        end={
          <ObjectHelpButton
            documentationUrl={schema?.documentation}
            kind={PROPOSED_CHANGE_OBJECT}
            className="ml-auto"
          />
        }
      />

      <ProposedChangeTabs
        showSchemaCheck={Boolean(
          pc.state?.value === OPEN_STATE && sourceBranchValue && destinationBranchValue
        )}
        sourceBranch={sourceBranchValue}
        proposedChangeId={proposedChangeId}
      />

      <Outlet
        context={
          {
            proposedChangeData: pc,
            metadata,
            sourceBranch: sourceBranchValue,
            destinationBranch: destinationBranchValue,
          } satisfies ProposedChangeOutletContext
        }
      />
    </Content.Card>
  );
}
