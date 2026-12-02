import { Button } from "@infrahub/ui";

import { Row } from "@/shared/components/container";
import { DateDisplay } from "@/shared/components/display/date-display";

interface TaskRunScopeNoticeProps {
  workflow?: string;
  since?: string;
  until?: string;
  onClear: () => void;
}

export function TaskRunScopeNotice({ workflow, since, until, onClear }: TaskRunScopeNoticeProps) {
  if (!workflow && !since && !until) return null;

  return (
    <Row className="items-center gap-1 px-3 pb-2 text-sm" data-testid="task-run-scope">
      <span>Runs</span>
      {workflow && (
        <span>
          of <span className="font-semibold">{workflow}</span>
        </span>
      )}
      {since && (
        <span className="flex items-center gap-1">
          {until ? "from" : "since"} <DateDisplay date={since} />
        </span>
      )}
      {until && (
        <span className="flex items-center gap-1">
          {since ? "to" : "until"} <DateDisplay date={until} />
        </span>
      )}
      <Button variant="ghost" size="xs" onPress={onClear}>
        Clear
      </Button>
    </Row>
  );
}
