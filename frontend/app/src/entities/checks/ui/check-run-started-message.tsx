import { Link } from "@/shared/components/ui/link";

import { CHECK_DEFINITION_KIND } from "@/entities/checks/domain/model/check-definition";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";

export function useCheckInstancesUrl() {
  const objectUrls = useObjectUrls();
  return (id: string, branch: string, kind = CHECK_DEFINITION_KIND) =>
    objectUrls.details(kind, id, { branch, at: null, tab: "instances" });
}

interface CheckInstancesLinkProps {
  url: string;
}

export function CheckInstancesLink({ url }: CheckInstancesLinkProps) {
  return <Link to={url}>View latest instances</Link>;
}

interface CheckRunStartedMessageProps extends CheckInstancesLinkProps {
  children: string;
}

export function CheckRunStartedMessage({ children, url }: CheckRunStartedMessageProps) {
  return (
    <>
      <span>{children}</span>
      <br />
      <CheckInstancesLink url={url} />
    </>
  );
}
