import { Link } from "@/shared/components/ui/link";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import type { MergeNotice } from "@/entities/schema-changes/ui/merge-overview";
import { useSchemaMigrationUrls } from "@/entities/schema-changes/ui/routing/schema-migrations-urls";

interface StagedSchemaLinkProps {
  branchName: string;
}

function StagedSchemaLink({ branchName }: StagedSchemaLinkProps) {
  const urls = useSchemaMigrationUrls();
  return (
    <Link className="font-medium" to={urls.staged(branchName)}>
      staged schema
    </Link>
  );
}

export function getMergeBlockers(
  result: BeforeMergeResult | null,
  branchName: string,
  hasStagedSchema?: boolean
): MergeNotice[] {
  const refusals = result?.refusals ?? [];
  const blockers: MergeNotice[] = refusals
    .filter((reason) => reason.kind === "OTHER")
    .map((reason) => ({
      key: reason.message,
      tone: "danger",
      icon: "mdi:close-octagon-outline",
      text: reason.message,
    }));

  const wasStaged = refusals.some((reason) => reason.kind === "STAGED_SCHEMA");
  if (hasStagedSchema || wasStaged) {
    const historical =
      hasStagedSchema === false || (hasStagedSchema === undefined && result?.out_of_date);
    blockers.unshift({
      key: "staged",
      tone: historical ? "muted" : "info",
      icon: "mdi:lock-outline",
      text: historical ? (
        <>
          A schema was staged on <strong>{branchName}</strong> when the pre-merge schema checks ran.
          Check again to refresh the results.
        </>
      ) : (
        <>
          Apply or discard the <StagedSchemaLink branchName={branchName} /> on{" "}
          <strong>{branchName}</strong> before merging.
        </>
      ),
    });
  }
  return blockers;
}
