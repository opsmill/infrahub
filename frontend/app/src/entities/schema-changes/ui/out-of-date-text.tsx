import { Explanation } from "@/entities/schema-changes/ui/explanation";
import { getOutOfDateReasons } from "@/entities/schema-changes/ui/result-on-main.view";

export function OutOfDateText({ here, mainBranchName }: { here: string; mainBranchName: string }) {
  return (
    <span className="inline-flex w-fit items-center gap-1.5 rounded-md bg-warning-surface px-2 py-1 font-medium text-warning text-xs">
      Out of date
      <Explanation label="What makes the check out of date">
        <ul className="flex list-disc flex-col gap-1 pl-4">
          {getOutOfDateReasons(here, mainBranchName).map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      </Explanation>
    </span>
  );
}
