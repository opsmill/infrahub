import { ScrollArea } from "@infrahub/ui";
import { ListBox } from "react-aria-components";
import * as R from "remeda";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { BranchListItem } from "@/entities/branches/ui/branch-list-item/branch-list-item";
import { useGetBranches } from "@/entities/branches/ui/queries/get-branches.query";
import { useBranchUrls } from "@/entities/branches/ui/routing/branch-urls";
import { HomeCard } from "@/entities/homepage/ui/home-card";

import { EmptyHomeCard } from "./empty-home-card";

interface BranchesWidgetProps {
  className?: string;
}

export const BranchesWidget = ({ className }: BranchesWidgetProps) => {
  const branchUrls = useBranchUrls();
  return (
    <HomeCard className={className}>
      <HomeCard.Title>
        <Row>
          <Icon icon={"mdi:source-branch"} /> Branches
        </Row>

        <HomeCard.Link to={branchUrls.list()}>
          View all <Icon icon={"mdi:chevron-right"} />
        </HomeCard.Link>
      </HomeCard.Title>

      <BranchesWidgetContent />
    </HomeCard>
  );
};

function BranchesWidgetContent() {
  const { data, isPending, error } = useGetBranches();

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (error) {
    return <ErrorScreen message={error.message} />;
  }

  if (data.length === 0) {
    return (
      <EmptyHomeCard
        title={"You don't have any open branches yet"}
        subtitle={"Create your first branch to start tracking changes."}
      />
    );
  }

  const [defaultBranches, otherBranches] = R.partition(data, (branch) => !!branch?.is_default);
  const sortedBranches = R.sortBy(otherBranches, [(x) => x.created_at ?? 0, "desc"]);
  const branches = [...defaultBranches, ...sortedBranches];

  return (
    <ScrollArea>
      <ListBox
        aria-label="Branches list"
        items={branches}
        className="flex h-full flex-col divide-y"
      >
        {(branch) => <BranchListItem branch={branch} />}
      </ListBox>
    </ScrollArea>
  );
}
