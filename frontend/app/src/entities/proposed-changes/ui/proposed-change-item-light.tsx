import { Tooltip } from "@infrahub/ui";
import { ListBoxItem } from "react-aria-components";
import { Link } from "react-router";

import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";

import { CHECK_OBJECT } from "@/entities/diff/domain/model/check";
import type { ProposedChangeItem } from "@/entities/proposed-changes/domain/use-cases/get-proposed-changes";
import { ProposedChangeDiffSummary } from "@/entities/proposed-changes/ui/diff-summary/proposed-change-diff-summary";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

type ProposedChangesItemLightProps = {
  proposedChange: ProposedChangeItem;
};

export const ProposedChangesItemLight = ({ proposedChange }: ProposedChangesItemLightProps) => {
  const { node, metadata } = proposedChange;

  return (
    <ListBoxItem className="flex items-center p-4">
      <div className="grid grow grid-cols-2 items-center">
        <ProposedChangesInfo
          id={node.id}
          name={node.name.value}
          isDraft={!!node.is_draft?.value}
          isApproved={!!node.approved_by.edges.length}
        />

        <ProposedChangesData
          id={node.id}
          branchName={node.source_branch?.value}
          comments={node.total_comments.value ?? 0}
          validations={node.validations.count}
          updatedAt={metadata.updated_at}
        />
      </div>
    </ListBoxItem>
  );
};

type ProposedChangesInfoProps = {
  id: string;
  name: string;
  isDraft: boolean;
  isApproved: boolean;
};

const ProposedChangesInfo = ({ id, name, isDraft, isApproved }: ProposedChangesInfoProps) => {
  const proposedChangeUrls = useProposedChangeUrls();

  return (
    <span className="flex max-w-full min-w-0 items-center gap-4 whitespace-nowrap">
      <Link
        to={proposedChangeUrls.details(id)}
        className={classNames("truncate font-semibold transition-all hover:text-foreground-muted")}
      >
        {name}
      </Link>

      <div className="shrink-0 space-x-2">
        {isDraft && <Badge variant={"gray-outline"}>draft</Badge>}
        {isApproved && <Badge variant={"blue-outline"}>approved</Badge>}
      </div>
    </span>
  );
};

type ProposedChangesDataProps = {
  id: string;
  branchName: string;
  comments: number;
  validations: number;
  updatedAt: string | null;
};

const ProposedChangesData = ({
  id,
  branchName,
  comments,
  validations,
  updatedAt,
}: ProposedChangesDataProps) => {
  return (
    <div className="grid grid-cols-7 items-center gap-4 text-foreground-muted">
      <ProposedChangesComments comments={comments} />

      <ProposedChangeDiffSummary
        proposedChangeId={id}
        branchName={branchName}
        className="col-span-3 flex items-center justify-center"
      />

      <ProposedChangesChecks validations={validations} />

      <DateDisplay date={updatedAt} containerClassName={"col-span-2 justify-end text-right"} />
    </div>
  );
};

const ProposedChangesComments = ({ comments }: { comments: number }) => {
  if (!comments) {
    return <div />;
  }

  return (
    <Tooltip message="Comments" nonInteractiveTrigger>
      <span className="flex items-center justify-center gap-1">
        <Icon icon={"mdi:comment-outline"} /> {comments}
      </span>
    </Tooltip>
  );
};

const ProposedChangesChecks = ({ validations }: { validations: number }) => {
  const { schema } = useSchema(CHECK_OBJECT);

  return (
    <Tooltip message="Checks" nonInteractiveTrigger>
      <span className="flex items-center justify-center">
        <Icon icon={schema?.icon ?? "mdi:check-circle-outline"} /> {validations}
      </span>
    </Tooltip>
  );
};
