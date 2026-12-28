import { Card, Spinner } from "@infrahub/ui";
import { useAtomValue } from "jotai";
import { Navigate, Outlet } from "react-router";

import { Col } from "@/shared/components/container";
import Content from "@/shared/components/layout/content";
import { useRequiredParams } from "@/shared/hooks/use-required-params";
import { useTitle } from "@/shared/hooks/useTitle";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { BranchDetailsHeader } from "@/entities/branches/ui/branch-details/branch-details-header";
import { BranchTabs } from "@/entities/branches/ui/branch-tabs";
import { BranchWorkingNotice } from "@/entities/branches/ui/branch-working-notice";
import { useBranchUrls } from "@/entities/branches/ui/routing/branch-urls";
import type { BranchDetailsOutletContext } from "@/entities/branches/ui/routing/use-branch-details-outlet";
import { listedBranchesState } from "@/entities/branches/ui/stores/listed-branches.atom";

function BranchDetailsLayout() {
  const branchUrls = useBranchUrls();

  const { branchName } = useRequiredParams("branchName");
  const branches = useAtomValue(listedBranchesState);

  if (branches.length === 0) {
    return (
      <Content.Card className="flex min-h-100 items-center justify-center p-5">
        <Spinner />
      </Content.Card>
    );
  }

  const branch = branches.find((b) => b.name === branchName);

  if (!branch) {
    return <Navigate replace to={branchUrls.list()} />;
  }

  return <BranchDetailsContent branch={branch} />;
}

function BranchDetailsContent({ branch }: { branch: BranchListItem }) {
  useTitle(`${branch.name} details`);

  return (
    <Content.Card>
      <BranchWorkingNotice branch={branch} />

      <BranchDetailsHeader branch={branch} />

      <Col className="gap-0 p-1 has-data-fills-page:min-h-0 has-data-fills-page:grow">
        {!branch.is_default && <BranchTabs />}
        <Card
          variant="panel"
          className="overflow-auto has-data-fills-page:min-h-0 has-data-fills-page:grow"
        >
          <Outlet context={{ branch } satisfies BranchDetailsOutletContext} />
        </Card>
      </Col>
    </Content.Card>
  );
}

export const Component = BranchDetailsLayout;
