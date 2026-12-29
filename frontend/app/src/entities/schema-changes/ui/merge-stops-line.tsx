import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import {
  findListedRevision,
  type MergeStop,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { useSelectedSchemaChangeId } from "@/entities/schema-changes/ui/hooks/use-selected-schema-change-id";
import { useGetSchemaChangeToMergeCount } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";
import {
  getMergeStopPlace,
  getMergeStopVersion,
  getNotCheckedAfterText,
} from "@/entities/schema-changes/ui/result-on-main.view";
import {
  useLoadedSchemaChanges,
  useSchemaChangeHistory,
} from "@/entities/schema-changes/ui/schema-change-history";

/** The place where the merge would stop, out of the applied schema changes of the branch as the history counts them. */
function BranchStopPlace({ stop, branchName }: { stop: MergeStop; branchName: string }) {
  const { data: count } = useGetSchemaChangeToMergeCount({ branchName });
  return getMergeStopPlace(stop, count ?? stop.total);
}

const VERSION_BUTTON = classNames(
  focusVisibleStyle,
  "rounded-sm font-mono text-foreground underline decoration-dotted underline-offset-2 hover:decoration-solid"
);

interface StopsLineProps {
  stops: MergeStop[];
  branchName: string;
  mainBranchName: string;
  here: string;
  /** Whether the line counts the schema changes left unchecked, which the steps of the merge count when they show. */
  isUncheckedCounted: boolean;
}

/**
 * "Stops at main's 00026 (2 of 3) and this branch's 00029 (5 of 6).", each version selecting its
 * schema change in the history when the history lists it.
 */
export function MergeStopsLine({
  stops,
  branchName,
  mainBranchName,
  here,
  isUncheckedCounted,
}: StopsLineProps) {
  const [, setSelectedId] = useSelectedSchemaChangeId();
  const changes = useLoadedSchemaChanges();
  const { query } = useSchemaChangeHistory();
  const hasMainStop = stops.some(({ side }) => side === "MAIN");
  const notChecked = stops.length === 1 && stops[0] ? getNotCheckedAfterText(stops[0]) : null;
  const unchecked = stops.reduce((total, stop) => total + stop.notCheckedAfter, 0);

  return (
    <>
      {stops.map((stop, index) => {
        const version = getMergeStopVersion(stop);
        const selectableId =
          stop.side === "MAIN" || query.hasNextPage || query.isPending
            ? stop.step.schema_change?.id
            : findListedRevision(stop.step, changes)?.id;
        const whose =
          stop.side === "MAIN" ? `${mainBranchName}'s ` : hasMainStop ? `${here}'s ` : "";
        return (
          <span key={stop.side}>
            {index === 0 ? "Stops at " : " and "}
            {whose}
            {version &&
              (selectableId ? (
                <button
                  type="button"
                  onClick={() => setSelectedId(selectableId)}
                  className={VERSION_BUTTON}
                >
                  {version}
                </button>
              ) : (
                <span className="font-mono">{version}</span>
              ))}
            <span className="tabular-nums">
              {version ? " (" : ""}
              {stop.side === "BRANCH" ? (
                <BranchStopPlace stop={stop} branchName={branchName} />
              ) : (
                getMergeStopPlace(stop, stop.total)
              )}
              {version ? ")" : ""}
            </span>
          </span>
        );
      })}
      .
      {isUncheckedCounted && unchecked > 0 && (
        <span className="tabular-nums">
          {" "}
          {notChecked
            ? `${notChecked.charAt(0).toUpperCase()}${notChecked.slice(1)}.`
            : `${pluralize(unchecked, "schema revision")} after them ${unchecked === 1 ? "isn't" : "aren't"} checked.`}
        </span>
      )}
    </>
  );
}
