import { Tooltip } from "@infrahub/ui";
import { ClockIcon } from "lucide-react";
import { ListBoxItem } from "react-aria-components";
import { Link } from "react-router";

import { DISPLAY_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";
import { Row } from "@/shared/components/container";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

import { CHECK_OBJECT } from "@/entities/diff/domain/model/check";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { useObjectTableContext } from "@/entities/nodes/object/ui/object-table/object-table-context";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { useSort } from "@/entities/nodes/sort/ui/hooks/use-sort";
import type { ProposedChangeItem } from "@/entities/proposed-changes/domain/use-cases/get-proposed-changes";
import { ProposedChangeDiffSummary } from "@/entities/proposed-changes/ui/diff-summary/proposed-change-diff-summary";
import { ProposedChangesActionCell } from "@/entities/proposed-changes/ui/proposed-changes-actions-cell";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import { TASK_OBJECT } from "@/entities/tasks/domain/model/task";

type ProposedChangesItemProps = {
  proposedChange: ProposedChangeItem;
};

export const ProposedChangesItem = ({ proposedChange }: ProposedChangesItemProps) => {
  const { permission, selectedSchema } = useObjectTableContext();
  const { appliedSort } = useSort(selectedSchema);
  const { node, metadata } = proposedChange;

  const showUpdatedAt = appliedSort.some((sort) => sort.field === "node_metadata__updated_at");

  return (
    <ListBoxItem className="flex items-center p-2">
      <div className="grid grow grid-cols-2 items-center">
        <ProposedChangesInfo
          id={node.id}
          name={node.name.value}
          author={metadata.created_by ? getNodeLabel(metadata.created_by) : undefined}
          state={node.state?.value}
          isDraft={!!node.is_draft?.value}
          isApproved={!!node.approved_by.edges.length}
          createdAt={metadata.created_at}
          updatedAt={showUpdatedAt ? metadata.updated_at : null}
          branchName={node.source_branch?.value}
        />

        <ProposedChangesData
          id={node.id}
          branchName={node.source_branch?.value}
          comments={node.total_comments.value ?? 0}
          validations={node.validations.count}
        />
      </div>

      <ProposedChangesActionCell
        objectId={node.id}
        objectLabel={node.display_label}
        permission={permission}
      />
    </ListBoxItem>
  );
};

type ProposedChangesInfoProps = {
  id: string;
  name: string;
  author?: string;
  state: string;
  isDraft: boolean;
  isApproved: boolean;
  createdAt: string | null;
  updatedAt?: string | null;
  branchName?: string;
};

const ProposedChangesInfo = ({
  id,
  name,
  author,
  isDraft,
  isApproved,
  createdAt,
  updatedAt,
  branchName,
}: ProposedChangesInfoProps) => {
  const proposedChangeUrls = useProposedChangeUrls();

  return (
    <div>
      <div className="flex flex-col gap-2">
        <span className="flex items-center space-x-4">
          <Link
            to={proposedChangeUrls.details(id)}
            className={classNames(
              "text-lg font-semibold transition-all hover:text-foreground-muted"
            )}
          >
            <Icon
              icon={"mdi:file-replace-outline"}
              className={classNames(
                "text-base",
                "text-green-700",
                isDraft && "text-subtle-muted",
                isApproved && "text-custom-blue-500"
              )}
            />{" "}
            {name}
          </Link>

          <div className="space-x-2">
            {isDraft && <Badge variant={"gray-outline"}>draft</Badge>}
            {isApproved && <Badge variant={"blue-outline"}>approved</Badge>}
          </div>
        </span>
        <Row className="gap-1 text-xs">
          <span className="flex items-center gap-1 font-semibold">
            <Icon icon={"mdi:source-branch"} />
            {branchName}
          </span>
          Opened <DateDisplay date={createdAt} /> by {author}
          {updatedAt && (
            <>
              <ClockIcon className="size-3" /> Updated <DateDisplay date={updatedAt} />
            </>
          )}
        </Row>
      </div>
    </div>
  );
};

type ProposedChangesDataProps = {
  id: string;
  branchName: string;
  comments: number;
  validations: number;
};

const ProposedChangesData = ({
  id,
  branchName,
  comments,
  validations,
}: ProposedChangesDataProps) => {
  return (
    <div className="grid grid-cols-2 items-center gap-4 pr-2">
      <ProposedChangeDiffSummary proposedChangeId={id} branchName={branchName} />
      <div className="flex flex-col items-end">
        <div className="flex items-center justify-end gap-4">
          <ProposedChangesChecks validations={validations} />
          <ProposedChangesTasks id={id} />
          <ProposedChangesComments comments={comments} />
        </div>
      </div>
    </div>
  );
};

const ProposedChangesComments = ({ comments }: { comments: number }) => {
  return (
    <Tooltip message="Comments" nonInteractiveTrigger>
      <span className="flex items-center gap-1">
        <Icon icon={"mdi:comment-outline"} /> {comments}
      </span>
    </Tooltip>
  );
};

const ProposedChangesChecks = ({ validations }: { validations: number }) => {
  const { schema } = useSchema(CHECK_OBJECT);

  return (
    <Tooltip message="Checks" nonInteractiveTrigger>
      <span className="flex items-center">
        <Icon icon={schema?.icon ?? "mdi:check-circle-outline"} /> {validations}
      </span>
    </Tooltip>
  );
};

const ProposedChangesTasks = ({ id }: { id: string }) => {
  const { schema } = useSchema(TASK_OBJECT);
  const { data } = useObjectsCount(
    {
      objectKind: TASK_OBJECT,
      filters: [{ name: "related_node__ids", value: [{ id }] }],
    },
    { staleTime: DISPLAY_QUERY_STALE_TIME_MS }
  );

  return (
    <Tooltip message="Tasks" nonInteractiveTrigger>
      <span className="flex items-center gap-1">
        <Icon icon={schema?.icon ?? "mdi:subtasks"} /> {data ?? 0}
      </span>
    </Tooltip>
  );
};
