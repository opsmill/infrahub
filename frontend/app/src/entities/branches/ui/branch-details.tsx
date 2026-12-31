import type React from "react";

import { Col, Row } from "@/shared/components/container";
import ErrorScreen from "@/shared/components/errors/error-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { BranchDeleteButton } from "@/entities/branches/ui/branch-delete-button";
import { BranchAttributes } from "@/entities/branches/ui/branch-details/branch-attributes";
import { BranchMergeButton } from "@/entities/branches/ui/branch-merge-button";
import { BranchProposeChangeButton } from "@/entities/branches/ui/branch-propose-change-button";
import { BranchRebaseButton } from "@/entities/branches/ui/branch-rebase-button";
import { BranchValidateButton } from "@/entities/branches/ui/branch-validate-button";
import { useGetBranchDetails } from "@/entities/branches/ui/queries/get-branch-details.query";
import { BranchRepositoriesCard } from "@/entities/repository/ui/branch-repositories/branch-repositories-card";
import { BranchTasksCard } from "@/entities/tasks/ui/branch-tasks/branch-tasks-card";

interface BranchDetailsProps {
  branchName: string;
  /** The label and value of the schema of the branch, placed among its details. */
  schemaRow?: React.ReactNode;
}

export const BranchDetails = ({ branchName, schemaRow }: BranchDetailsProps) => {
  const { isPending, error, data: branch } = useGetBranchDetails({ branchName });

  if (isPending) {
    return <LoadingIndicator className="h-59.75" />;
  }

  if (error) {
    return <ErrorScreen message="Something went wrong when fetching the branch details." />;
  }

  if (!branch) {
    return <NoDataFound message={`Branch ${branchName} does not exists.`} />;
  }

  return (
    <Col className="p-2">
      <BranchAttributes branch={branch} schemaRow={schemaRow} />

      {!branch.is_default && (
        <>
          <BranchRepositoriesCard branchName={branch.name} syncWithGit={!!branch.sync_with_git} />

          <Row className="flex-wrap">
            <BranchMergeButton key={branch.id} branch={branch} />
            <BranchProposeChangeButton branch={branch} />
            <BranchRebaseButton branch={branch} />
            <BranchValidateButton branch={branch} />
            <BranchDeleteButton branch={branch} />
          </Row>

          <BranchTasksCard branchName={branch.name} />
        </>
      )}
    </Col>
  );
};
