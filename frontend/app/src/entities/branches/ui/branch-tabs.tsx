import { Row } from "@/shared/components/container";
import { LinkTab } from "@/shared/components/ui/link";
import { useRequiredParams } from "@/shared/hooks/use-required-params";

import { useBranchUrls } from "@/entities/branches/ui/routing/branch-urls";

export function BranchTabs() {
  const branchUrls = useBranchUrls();

  const { branchName } = useRequiredParams("branchName");

  return (
    <nav aria-label="Tabs">
      <Row className="items-end gap-4 px-4">
        <LinkTab to={branchUrls.details(branchName)}>Details</LinkTab>
        <LinkTab to={branchUrls.details(branchName, "data")}>Data</LinkTab>
        <LinkTab to={branchUrls.details(branchName, "files")}>Files</LinkTab>
        <LinkTab to={branchUrls.details(branchName, "artifacts")}>Artifacts</LinkTab>
        <LinkTab to={branchUrls.details(branchName, "schema")}>Schema</LinkTab>
        <LinkTab to={branchUrls.details(branchName, "schema-migrations")}>
          Schema Migrations
        </LinkTab>
      </Row>
    </nav>
  );
}
