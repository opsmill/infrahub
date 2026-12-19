import { CountBadge } from "@/shared/components/display/count-badge";

import type { LeftOutOperation } from "@/entities/schema-changes/domain/model/schema-change";
import { getOperationTitle } from "@/entities/schema-changes/domain/rules/schema-operation";
import { formatEnumValue } from "@/entities/schema-changes/ui/schema-change.view";

/** The operations of a schema change that a step did not apply, each with the reason. */
export function LeftOutOperations({ leftOut }: { leftOut: LeftOutOperation[] }) {
  return (
    <div className="flex flex-col gap-1.5">
      <h4 className="flex items-center gap-2 font-medium text-sm">
        Operations left out
        <CountBadge count={leftOut.length} variant="pill" />
      </h4>
      <ul className="flex flex-col gap-1 text-sm">
        {leftOut.map(({ operation, reason }) => (
          <li key={operation.position}>
            {getOperationTitle(operation)}
            <span className="text-foreground-muted"> · {formatEnumValue(reason)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
