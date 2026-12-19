import { getBranchSchemaVersionFromApi } from "@/entities/schema-changes/api/get-branch-schema-version-from-api";
import { getLatestAppliedVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { throwOnGraphQLErrors } from "@/entities/schema-changes/domain/use-cases/get-schema-changes";

/** The version of the schema of the branch, or null when no schema change is applied on it. */
export async function getBranchSchemaVersion({
  branchName,
}: {
  branchName: string;
}): Promise<number | null> {
  const { data, errors } = await getBranchSchemaVersionFromApi({ branchName });
  throwOnGraphQLErrors(errors);

  return getLatestAppliedVersion(
    (data?.InfrahubSchemaChange.edges ?? []).map(({ node }) => ({ version: node.version ?? null }))
  );
}
