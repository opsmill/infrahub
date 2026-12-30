import { Link } from "@/shared/components/ui/link";
import { QSP } from "@/shared/config/qsp";

import { getBranchQsp } from "@/entities/branches/ui/routing/branch-urls";
import { CHECK_DEFINITION_KIND } from "@/entities/checks/domain/model/check-definition";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";

interface CheckInstancesLinkProps {
  definitionKind?: string;
  definitionId: string;
  branchName: string;
}

export function CheckInstancesLink({
  definitionKind = CHECK_DEFINITION_KIND,
  definitionId,
  branchName,
}: CheckInstancesLinkProps) {
  const instancesUrl = getObjectDetailsUrl(
    definitionKind,
    definitionId,
    [getBranchQsp(branchName), { name: QSP.DATETIME, exclude: true }],
    "instances"
  );

  return <Link to={instancesUrl}>View latest instances</Link>;
}

export function CheckRunStartedMessage({
  children,
  ...props
}: CheckInstancesLinkProps & { children: string }) {
  return (
    <>
      <span>{children}</span>
      <br />
      <CheckInstancesLink {...props} />
    </>
  );
}
