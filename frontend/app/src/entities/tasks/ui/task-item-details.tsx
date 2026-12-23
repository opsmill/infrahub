import { Card } from "@infrahub/ui";
import React from "react";
import { useParams } from "react-router";

import { DateDisplay } from "@/shared/components/display/date-display";
import { InlineDisplay } from "@/shared/components/display/inline-display";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { SearchInput } from "@/shared/components/inputs/search-input";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { List } from "@/shared/components/table/list";
import { Badge } from "@/shared/components/ui/badge";
import { Id } from "@/shared/components/ui/id";
import { Link } from "@/shared/components/ui/link";
import { QSP } from "@/shared/config/qsp";

import { CHECK_DEFINITION_KIND } from "@/entities/checks/domain/model/check-definition";
import { CheckInstancesLink } from "@/entities/checks/ui/check-run-started-message";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";
import { getSchema } from "@/entities/schema/domain/use-cases/get-schema";
import {
  CHECK_DEFINITION_RUN_WORKFLOW,
  WORKFLOW_TYPE_LABELS,
} from "@/entities/tasks/domain/model/task";
import { useGetTaskDetails } from "@/entities/tasks/ui/queries/get-task-details.query";

import { Logs, type tLog } from "./logs";

export const getStateBadge: { [key: string]: any } = {
  SCHEDULED: <Badge variant={"blue"}>SCHEDULED</Badge>,
  PENDING: <Badge variant={"blue-outline"}>PENDING</Badge>,
  RUNNING: <Badge variant={"green-outline"}>RUNNING</Badge>,
  COMPLETED: <Badge variant={"green"}>COMPLETED</Badge>,
  FAILED: <Badge variant={"red"}>FAILED</Badge>,
  CANCELLED: <Badge variant={"red-outline"}>CANCELLED</Badge>,
  CRASHED: <Badge variant={"yellow"}>CRASHED</Badge>,
  PAUSED: <Badge variant={"blue-outline"}>PAUSED</Badge>,
  CANCELLING: <Badge variant={"gray"}>CANCELLING</Badge>,
};

interface TaskItemDetailsProps {
  ref?: React.Ref<{ refetch: () => void }>;
}

export const TaskItemDetails = ({ ref }: TaskItemDetailsProps) => {
  const [search, setSearch] = React.useState("");

  const { taskId } = useParams();
  const ids = taskId ? [taskId] : undefined;

  const { isLoading, error, data, refetch } = useGetTaskDetails({ ids });

  // Provide refetch function to parent
  React.useImperativeHandle(ref, () => ({ refetch }));

  if (error) {
    return <ErrorScreen message="Something went wrong when fetching list." />;
  }

  if (isLoading) {
    return <LoadingIndicator message="Loading task..." className="h-100" />;
  }

  const edges = data ?? [];

  const columns = [
    {
      name: "id",
      label: "ID",
    },
    {
      name: "title",
      label: "Title",
    },
    {
      name: "state",
      label: "State",
    },
    {
      name: "related_nodes",
      label: "Related nodes",
    },
    {
      name: "progress",
      label: "Progress",
    },
    {
      name: "workflow_type",
      label: "Type",
    },
    {
      name: "updated_at",
      label: "Updated at",
    },
  ];

  const object = edges[0];

  if (!object) {
    return <ErrorScreen message="Task not found." />;
  }

  const row = {
    values: {
      id: object.id,
      title: object.title,
      state: object.state ? getStateBadge[object.state] : null,
      related_nodes: (
        <InlineDisplay
          items={(object.related_nodes ?? []).filter((node) => !!node)}
          render={(item) => {
            if (typeof item === "string") return null;

            if (!item.id || !item.kind) return null;

            const relatedNode = (
              <Link
                key={item.id}
                to={getObjectDetailsUrl(item.kind, item.id, [
                  { name: QSP.BRANCH, value: object.branch ?? undefined },
                ])}
              >
                <Id
                  id={item.id}
                  kind={item.kind}
                  branch={object.branch ?? undefined}
                  date={new Date(object.updated_at)}
                  preventCopy
                />
              </Link>
            );

            if (object.workflow !== CHECK_DEFINITION_RUN_WORKFLOW || !object.branch)
              return relatedNode;
            const { schema } = getSchema(item.kind);
            if (
              item.kind !== CHECK_DEFINITION_KIND &&
              !(schema && isOfKind(CHECK_DEFINITION_KIND, schema))
            )
              return relatedNode;

            return (
              <React.Fragment key={item.id}>
                {relatedNode}
                <CheckInstancesLink
                  definitionKind={item.kind}
                  definitionId={item.id}
                  branchName={object.branch}
                />
              </React.Fragment>
            );
          }}
        />
      ),
      progress: object.progress,
      workflow_type: object.workflow_type ? WORKFLOW_TYPE_LABELS[object.workflow_type] : null,
      updated_at: <DateDisplay date={object.updated_at} />,
    },
  };

  const logs = (object.logs?.edges ?? [])
    .map((edge: any) => edge.node)
    .filter((log: tLog) => {
      if (!search) return true;

      return (
        log.message?.includes(search) || log.severity?.includes(search) || log.id?.includes(search)
      );
    });

  const count = logs.length;

  return (
    <div className="flex flex-1 flex-col">
      <List columns={columns} row={row} />

      <Card className="m-4 overflow-hidden p-2">
        <div className="mb-2 flex">
          <h2 className="m-2 ml-0 flex-1 font-semibold text-foreground">Task Logs ({count})</h2>

          <div className="flex flex-1 justify-end">
            <SearchInput
              onChange={setSearch}
              placeholder="Search logs from message or severity"
              className="min-w-96"
            />
          </div>
        </div>

        <Logs logs={logs} />
      </Card>
    </div>
  );
};
