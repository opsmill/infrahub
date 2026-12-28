import {
  Autocomplete,
  Breadcrumb,
  BreadcrumbItem,
  Breadcrumbs,
  ListBox,
  ListBoxItem,
  MenuTrigger,
  Popover,
  PopoverDialog,
} from "@infrahub/ui";
import { useParams } from "react-router";

import { Icon } from "@/shared/components/display/icon";

import { useGetBranches } from "@/entities/branches/ui/queries/get-branches.query";
import { useBranchUrls } from "@/entities/branches/ui/routing/branch-urls";
import { BreadcrumbSelectorTrigger } from "@/entities/navigation/ui/breadcrumbs/items/breadcrumb-selector-trigger";

export function BreadcrumbBranches() {
  const branchUrls = useBranchUrls();
  const { branchName } = useParams();

  return (
    <Breadcrumbs data-testid="breadcrumb-branches">
      <BreadcrumbItem href={branchUrls.list()}>Branches</BreadcrumbItem>
      {branchName && <BreadcrumbBranchSelector currentBranchName={branchName} />}
    </Breadcrumbs>
  );
}

interface BreadcrumbBranchSelectorProps {
  currentBranchName: string;
}

export function BreadcrumbBranchSelector({ currentBranchName }: BreadcrumbBranchSelectorProps) {
  const branchUrls = useBranchUrls();
  const { data: branches = [] } = useGetBranches();
  return (
    <Breadcrumb>
      <MenuTrigger>
        <BreadcrumbSelectorTrigger>{currentBranchName}</BreadcrumbSelectorTrigger>

        <Popover>
          <PopoverDialog aria-label="Branch selector">
            {({ close }) => (
              <Autocomplete>
                <ListBox
                  items={branches}
                  emptyMessage="No branches found."
                  className="p-1"
                  onAction={close}
                >
                  {(branch) => (
                    <ListBoxItem textValue={branch.name} href={branchUrls.details(branch.name)}>
                      <Icon icon="mdi:source-branch" /> {branch.name}
                    </ListBoxItem>
                  )}
                </ListBox>
              </Autocomplete>
            )}
          </PopoverDialog>
        </Popover>
      </MenuTrigger>
    </Breadcrumb>
  );
}
