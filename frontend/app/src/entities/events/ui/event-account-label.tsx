import { NodeLabel } from "@/entities/nodes/object/ui/node-label";
import { ACCOUNT_OBJECT } from "@/entities/role-manager/domain/model/account";

type EventAccountLabelProps = {
  accountId?: string | null;
  occurredAt: string;
};

export const EventAccountLabel = ({ accountId, occurredAt }: EventAccountLabelProps) => {
  return <NodeLabel id={accountId} kind={ACCOUNT_OBJECT} knownToExistAt={new Date(occurredAt)} />;
};
