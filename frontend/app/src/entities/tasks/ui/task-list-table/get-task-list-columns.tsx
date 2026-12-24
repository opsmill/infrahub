import { LinkButton, Tooltip } from "@infrahub/ui";
import { type ColumnDef, createColumnHelper } from "@tanstack/react-table";

import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { InlineDisplay } from "@/shared/components/display/inline-display";
import { COLUMN_MAX_WIDTH, cellHeaderStyle, cellsStyle } from "@/shared/components/table/style";
import { TableCell } from "@/shared/components/table/table-cell";
import { Id } from "@/shared/components/ui/id";
import { Link } from "@/shared/components/ui/link";
import { QSP } from "@/shared/config/qsp";
import { classNames } from "@/shared/utils/common";

import { StickyLeftCell } from "@/entities/nodes/object/ui/object-table/cells/style";
import { TableColumnHeader } from "@/entities/nodes/object/ui/object-table/cells/table-column-header";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";
import { WORKFLOW_TYPE_LABELS } from "@/entities/tasks/domain/model/task";
import { getWorkflowLabel } from "@/entities/tasks/domain/rules/get-workflow-label";
import type { getTaskList } from "@/entities/tasks/domain/use-cases/get-task-list";
import { getStateBadge } from "@/entities/tasks/ui/task-item-details";
import {
  TASK_FILTER_CONDITIONS,
  type TaskFieldSchemas,
} from "@/entities/tasks/ui/task-list-table/task-list-fields";

type TaskListRow = Awaited<ReturnType<typeof getTaskList>>[number];

const columnHelper = createColumnHelper<TaskListRow>();

// Like the object lists, every column is capped and the last one takes the free width.
export const taskListGridTemplateColumns = (columnCount: number) =>
  columnCount <= 1 ? "1fr" : `repeat(${columnCount - 1}, fit-content(${COLUMN_MAX_WIDTH})) 1fr`;

interface GetTaskListColumnsParams {
  fields: TaskFieldSchemas;
  getTaskUrl: (taskId: string) => string;
  showRelatedNodes: boolean;
  hideColumn: (fieldName: string) => void;
}

export function getTaskListColumns({
  fields,
  getTaskUrl,
  showRelatedNodes,
  hideColumn,
}: GetTaskListColumnsParams): Array<ColumnDef<TaskListRow>> {
  return [
    columnHelper.display({
      id: "title",
      header: () => <TaskIdentifierHeader role="columnheader" />,
      cell: ({ row }) => <TaskTitleCell task={row.original} href={getTaskUrl(row.original.id)} />,
    }),
    columnHelper.display({
      id: "branch",
      header: () => <TaskColumnHeader columnSchema={fields.branch} hideColumn={hideColumn} />,
      cell: ({ row }) => (
        <TableCell role="cell">
          <span className="truncate">{row.original.branch}</span>
        </TableCell>
      ),
    }),
    columnHelper.display({
      id: "state",
      header: () => <TaskColumnHeader columnSchema={fields.state} hideColumn={hideColumn} />,
      cell: ({ row }) => (
        <TableCell role="cell">
          {row.original.state ? getStateBadge[row.original.state] : null}
        </TableCell>
      ),
    }),
    ...(showRelatedNodes
      ? [
          columnHelper.display({
            id: "related_nodes",
            header: () => (
              <TaskColumnHeader
                columnSchema={fields.related_nodes}
                hideColumn={hideColumn}
                isDisabled
              />
            ),
            cell: ({ row }) => <RelatedNodesCell task={row.original} />,
          }),
        ]
      : []),
    columnHelper.display({
      id: "progress",
      header: () => (
        <TaskColumnHeader columnSchema={fields.progress} hideColumn={hideColumn} isDisabled />
      ),
      cell: ({ row }) => <TableCell role="cell">{row.original.progress}</TableCell>,
    }),
    columnHelper.display({
      id: "workflow",
      header: () => <TaskColumnHeader columnSchema={fields.workflow} hideColumn={hideColumn} />,
      cell: ({ row }) => (
        <TableCell role="cell">
          <span className="truncate">{getWorkflowLabel(row.original.workflow ?? null)}</span>
        </TableCell>
      ),
    }),
    columnHelper.display({
      id: "workflow_type",
      header: () => (
        <TaskColumnHeader columnSchema={fields.workflow_type} hideColumn={hideColumn} />
      ),
      cell: ({ row }) => (
        <TableCell role="cell">
          {row.original.workflow_type ? WORKFLOW_TYPE_LABELS[row.original.workflow_type] : null}
        </TableCell>
      ),
    }),
    columnHelper.display({
      id: "updated_at",
      header: () => (
        <TaskColumnHeader columnSchema={fields.updated_at} hideColumn={hideColumn} isDisabled />
      ),
      cell: ({ row }) => (
        <TableCell role="cell">
          <DateDisplay date={row.original.updated_at} />
        </TableCell>
      ),
    }),
  ];
}

// The task list has no bulk action, so its identifier column has no selection checkbox.
function TaskIdentifierHeader({ role }: { role: React.AriaRole }) {
  return (
    <div role={role} className={classNames(cellsStyle, cellHeaderStyle, "left-0 z-10")}>
      <Icon icon="mdi:shield-check" className="text-subtle-muted" />
      <span className="truncate">Task</span>
    </div>
  );
}

function TaskTitleCell({ task, href }: { task: TaskListRow; href: string }) {
  return (
    <StickyLeftCell role="cell" data-testid={`task-title-cell-${task.id}`}>
      <Tooltip message={task.title}>
        <LinkButton
          variant="ghost"
          size="sm"
          href={href}
          className="-mx-1 min-w-0 shrink rounded-xl px-2 text-accent hover:underline"
        >
          <span className="truncate">{task.title}</span>
        </LinkButton>
      </Tooltip>
    </StickyLeftCell>
  );
}

interface TaskColumnHeaderProps {
  columnSchema: AttributeSchema;
  hideColumn: (fieldName: string) => void;
  /** For a column the task request cannot filter on. */
  isDisabled?: boolean;
}

function TaskColumnHeader({ columnSchema, hideColumn, isDisabled }: TaskColumnHeaderProps) {
  return (
    <TableColumnHeader
      columnSchema={columnSchema}
      filterConditions={TASK_FILTER_CONDITIONS}
      isExactMatch
      isDisabled={isDisabled}
      onHideColumn={() => hideColumn(columnSchema.name)}
      role="columnheader"
    />
  );
}

function RelatedNodesCell({ task }: { task: TaskListRow }) {
  return (
    <TableCell role="cell">
      <InlineDisplay
        items={task.related_nodes?.filter((node) => !!node) ?? []}
        render={(item) => {
          if (typeof item === "string") return null;
          if (!item.id || !item.kind) return null;

          return (
            <Link
              key={item.id}
              to={getObjectDetailsUrl(item.kind, item.id, [
                { name: QSP.BRANCH, value: task.branch },
              ])}
            >
              <Id
                id={item.id}
                kind={item.kind}
                branch={task.branch}
                date={new Date(task.updated_at)}
                preventCopy
              />
            </Link>
          );
        }}
      />
    </TableCell>
  );
}
