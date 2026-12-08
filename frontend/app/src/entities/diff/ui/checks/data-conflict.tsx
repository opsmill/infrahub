import { useAtomValue } from "jotai";
import { Link } from "react-router";

import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { Id } from "@/shared/components/ui/id";
import { classNames } from "@/shared/utils/common";

import { BadgeConflict } from "@/entities/diff/ui/diff-badge";
import { DiffRow } from "@/entities/diff/ui/node-diff/utils";
import { useProposedChange } from "@/entities/proposed-changes/ui/hooks/use-proposed-change";
import { getProposedChangeDetailsUrl } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { schemaKindLabelState } from "@/entities/schema/stores/schemaKindLabel.atom";

type Change = {
  branch: string;
  previous: string;
  new: string;
};

type DataConflictProps = {
  id: string;
  kind: string;
  name: string;
  changes: Array<Change>;
};

/** The conflicts are stored as JSON, so each one is checked before it is rendered. */
export const isDataConflict = (value: unknown): value is DataConflictProps =>
  typeof value === "object" &&
  value !== null &&
  "id" in value &&
  typeof value.id === "string" &&
  "kind" in value &&
  typeof value.kind === "string" &&
  "name" in value &&
  typeof value.name === "string" &&
  "changes" in value &&
  Array.isArray(value.changes);

export const DataConflict = ({ id, changes, kind, name }: DataConflictProps) => {
  const proposedChange = useProposedChange();
  const schemaLabels = useAtomValue(schemaKindLabelState);

  if (!changes) {
    return null;
  }

  const url = `${getProposedChangeDetailsUrl(proposedChange.id, "data")}#${id}`;

  const destinationBranch = proposedChange.destination_branch.value;

  const destinationChange = changes.find((change) => {
    return change.branch === destinationBranch;
  });

  const branchChange = changes.find((change) => {
    return change.branch !== destinationBranch;
  });

  return (
    <div>
      <div className="mb-2 flex items-center">
        <Badge className="mr-2">{schemaLabels[kind]}</Badge>

        <Id id={id} kind={kind} />
      </div>

      <Link to={url}>
        <DiffRow
          className="group overflow-hidden rounded-sm pl-0 transition-all hover:bg-yellow-100 dark:hover:bg-yellow-400/15"
          iconClassName="left-4"
          hasConflicts
          title={
            <div className={classNames("flex items-center justify-between pr-2 pl-4")}>
              <div className="flex items-center gap-2 py-3 font-semibold">
                {name}
                <BadgeConflict>Conflict</BadgeConflict>
              </div>
            </div>
          }
          left={
            <div className="flex items-center gap-2">
              {destinationChange?.previous}
              <Icon icon="mdi:chevron-right" />
              <Badge variant="yellow" className="font-medium">
                {destinationChange?.new}
              </Badge>
            </div>
          }
          leftClassName={classNames("font-normal group-hover:bg-content-strong transition-all")}
          right={
            <div className="flex items-center gap-2">
              {branchChange?.previous}
              <Icon icon="mdi:chevron-right" />
              <Badge variant="yellow" className="font-medium">
                {branchChange?.new}
              </Badge>
            </div>
          }
          rightClassName={classNames("font-normal group-hover:bg-content-muted transition-all")}
        />
      </Link>
    </div>
  );
};
