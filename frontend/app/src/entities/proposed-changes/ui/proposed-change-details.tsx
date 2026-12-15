import { Card, CardContent, CardHeader, Tooltip } from "@infrahub/ui";
import type { HTMLAttributes } from "react";
import { useNavigate, useParams } from "react-router";

import { constructPath } from "@/shared/api/rest/fetch";
import Accordion from "@/shared/components/display/accordion";
import { Avatar } from "@/shared/components/display/avatar";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { MarkdownRender } from "@/shared/components/editor/markdown/markdown-render";
import { type Property, PropertyList } from "@/shared/components/table/property-list";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import type { GetProposedChangeDetailsResult } from "@/entities/proposed-changes/domain/use-cases/get-proposed-change-details";
import { PcActionButton } from "@/entities/proposed-changes/ui/action-button/pc-action-button";
import { PcReviewButton } from "@/entities/proposed-changes/ui/action-button/pc-review-button";
import { getProposedChangesStateBadgeType } from "@/entities/proposed-changes/ui/get-proposed-changes-state-badge-type";
import { Overview } from "@/entities/proposed-changes/ui/overview";
import { ProposedChangeEditTrigger } from "@/entities/proposed-changes/ui/proposed-change-edit-trigger";
import { getProposedChangeDetailsUrl } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { MergeCheckOnMainSummary } from "@/entities/schema-changes/ui/merge-check-on-main-summary";
import {
  PROPOSED_CHANGE_MERGE_WORKFLOW,
  TASK_ONGOING_STATES,
} from "@/entities/tasks/domain/model/task";
import { useCheckTaskDetails } from "@/entities/tasks/ui/queries/check-task-details.query";
import { TaskDisplay } from "@/entities/tasks/ui/task-display";

interface ProposedChangeDetailsProps
  extends HTMLAttributes<HTMLDivElement>,
    GetProposedChangeDetailsResult {}

export const ProposedChangeDetails = ({
  proposedChangeData,
  metadata,
  className,
  ...props
}: ProposedChangeDetailsProps) => {
  const { proposedChangeId } = useParams();
  const navigate = useNavigate();

  const { isPending: loadingCheck, data: checkCount } = useCheckTaskDetails(
    {
      workflow: [PROPOSED_CHANGE_MERGE_WORKFLOW],
      state: TASK_ONGOING_STATES,
      relatedNodes: proposedChangeId ? [proposedChangeId] : undefined,
    },
    {
      refetchInterval: 10_000,
      refetchIntervalInBackground: true,
    }
  );

  const rejectedBy = proposedChangeData?.rejected_by?.edges?.map((edge) => edge.node) ?? [];
  const approvedBy = proposedChangeData?.approved_by?.edges?.map((edge) => edge.node) ?? [];
  const reviewers = proposedChangeData?.reviewers?.edges?.map((edge) => edge.node) ?? [];

  const path = constructPath("/proposed-changes");
  const state = proposedChangeData?.state?.value;
  const isDraft = proposedChangeData?.is_draft?.value;

  const proposedChangeProperties: Property[] = [
    {
      name: "ID",
      value: proposedChangeData.id,
    },
    {
      name: "State",
      value: (
        <>
          <Badge variant={getProposedChangesStateBadgeType(state)}>{state}</Badge>

          {isDraft && (
            <Badge variant={"gray"} className="ml-2">
              draft
            </Badge>
          )}
        </>
      ),
    },
    {
      name: "Source branch",
      value: (
        <Badge variant="blue">
          <Icon icon="mdi:layers-triple" className="mr-1" />
          {proposedChangeData?.source_branch?.value}
        </Badge>
      ),
    },
    {
      name: "Destination branch",
      value: (
        <Badge variant="green">
          <Icon icon="mdi:layers-triple" className="mr-1" />
          {proposedChangeData?.destination_branch?.value}
        </Badge>
      ),
    },
    {
      name: "Schema migrations",
      value: (
        <MergeCheckOnMainSummary
          branchName={proposedChangeData.source_branch?.value ?? ""}
          detailsUrl={getProposedChangeDetailsUrl(proposedChangeData.id, "schema-migrations")}
        />
      ),
    },
    {
      name: "Created by",
      value: metadata.created_by ? (
        <Tooltip message={getNodeLabel(metadata.created_by)} nonInteractiveTrigger>
          <Avatar
            size={"sm"}
            name={getNodeLabel(metadata.created_by)}
            className="bg-custom-blue-green"
          />
        </Tooltip>
      ) : (
        "-"
      ),
    },
    {
      name: "Created at",
      value: <DateDisplay date={metadata.created_at} />,
    },
    {
      name: "Updated by",
      value: metadata.updated_by ? (
        <Tooltip message={getNodeLabel(metadata.updated_by)} nonInteractiveTrigger>
          <Avatar
            size="sm"
            name={getNodeLabel(metadata.updated_by)}
            className="bg-custom-blue-green"
          />
        </Tooltip>
      ) : (
        "-"
      ),
    },
    {
      name: "Updated at",
      value: <DateDisplay date={metadata.updated_at} />,
    },
    {
      name: "Reviewers",
      value: (
        <div className="flex flex-wrap gap-2">
          {reviewers.map((reviewer: any, index: number) => (
            <Tooltip key={index} message={getNodeLabel(reviewer)} nonInteractiveTrigger>
              <Avatar size={"sm"} name={getNodeLabel(reviewer)} />
            </Tooltip>
          ))}
        </div>
      ),
    },
    {
      name: "Approved by",
      value: (
        <div className="flex flex-wrap gap-2">
          {approvedBy.map((user: any, index: number) => (
            <Tooltip key={index} message={getNodeLabel(user)} nonInteractiveTrigger>
              <Avatar size={"sm"} name={getNodeLabel(user)} />
            </Tooltip>
          ))}
        </div>
      ),
    },
    {
      name: "Rejected by",
      value: (
        <div className="flex flex-wrap gap-2">
          {rejectedBy.map((user: any, index: number) => (
            <Tooltip key={index} message={getNodeLabel(user)} nonInteractiveTrigger>
              <Avatar size={"sm"} name={getNodeLabel(user)} />
            </Tooltip>
          ))}
        </div>
      ),
    },
  ];

  return (
    <div className="flex grow flex-col gap-2.5 bg-background p-2.5">
      {!loadingCheck && !!checkCount && (
        <Card>
          <CardContent>
            <Accordion title={<div className="font-normal text-xs">Actions in progress</div>}>
              <div className="mt-2">
                <TaskDisplay
                  relatedNode={proposedChangeId}
                  workflow={[PROPOSED_CHANGE_MERGE_WORKFLOW]}
                />
              </div>
            </Accordion>
          </CardContent>
        </Card>
      )}

      <div className={classNames("grid grid-cols-3 items-start gap-2", className)} {...props}>
        <div className="col-start-1 col-end-3 space-y-2">
          {proposedChangeData?.description?.value && (
            <Card data-testid="pc-description">
              <CardHeader className="flex items-center gap-2">
                <Avatar
                  name={metadata.created_by ? getNodeLabel(metadata.created_by) : ""}
                  size="sm"
                />

                {metadata.created_by ? getNodeLabel(metadata.created_by) : ""}

                <DateDisplay
                  date={proposedChangeData.description.updated_at}
                  className="ml-auto font-normal text-foreground-muted text-xs"
                />
              </CardHeader>

              <MarkdownRender markdownText={proposedChangeData.description.value} className="m-2" />
            </Card>
          )}

          <Overview />
        </div>

        <Card className="col-start-3 col-end-4 min-w-75">
          <CardHeader className="flex items-center justify-between">
            <div
              onClick={() => navigate(path)}
              className="cursor-pointer font-semibold text-base text-foreground leading-6 hover:underline"
            >
              Proposed change
            </div>

            <ProposedChangeEditTrigger proposedChangesDetails={proposedChangeData} />
          </CardHeader>

          <PropertyList properties={proposedChangeProperties} />

          <div className="flex grow gap-2 border-t p-2">
            <PcReviewButton />
            <PcActionButton />
          </div>
        </Card>
      </div>
    </div>
  );
};
