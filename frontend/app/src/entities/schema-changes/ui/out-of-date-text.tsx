import { Explanation } from "@/entities/schema-changes/ui/explanation";
import { getOutOfDateReasons } from "@/entities/schema-changes/ui/result-on-main.view";

/** "Out of date: something changed after this check", with the events that make it so behind a "?". */
export function OutOfDateText({ here, mainBranchName }: { here: string; mainBranchName: string }) {
  return (
    <>
      Out of date: something changed after this check{" "}
      <Explanation label="What makes the check out of date">
        <ul className="flex list-disc flex-col gap-1 pl-4">
          {getOutOfDateReasons(here, mainBranchName).map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      </Explanation>
    </>
  );
}
