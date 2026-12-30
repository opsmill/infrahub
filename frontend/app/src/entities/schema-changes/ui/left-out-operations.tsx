import { CountBadge } from "@/shared/components/display/count-badge";

import type { LeftOutOperation } from "@/entities/schema-changes/domain/model/schema-change";
import { getOperationTitle } from "@/entities/schema-changes/domain/rules/schema-operation";
import {
  getLeftOutReason,
  getOperationRowId,
} from "@/entities/schema-changes/ui/schema-change.view";

/** The operations of a schema change that a step did not apply, each with the reason. */
export function LeftOutOperations({
  leftOut,
  mainBranchName,
  focusable,
}: {
  leftOut: LeftOutOperation[];
  mainBranchName: string;
  focusable?: boolean;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <h4 className="flex items-center gap-2 text-sm font-medium">
        Operations left out
        <CountBadge count={leftOut.length} variant="pill" />
      </h4>
      <ul className="flex flex-col gap-1 text-sm">
        {leftOut.map(({ operation, reason }) => (
          <li
            key={operation.position}
            id={focusable ? getOperationRowId(operation.position) : undefined}
            tabIndex={focusable ? -1 : undefined}
          >
            {getOperationTitle(operation)}
            <span className="text-foreground-muted">
              {" "}
              · {getLeftOutReason(reason, mainBranchName)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
