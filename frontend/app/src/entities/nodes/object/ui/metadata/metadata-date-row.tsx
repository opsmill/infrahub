import { Link } from "@/shared/components/ui/link";
import { useFormatDate } from "@/shared/context/date-preferences-context";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { MetadataRow, MetadataRowValue } from "@/entities/nodes/object/ui/metadata/metadata-list";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import { SYSTEM_ACCOUNT_ID } from "@/entities/role-manager/domain/model/account";

interface MetadataDateRowProps {
  label: string;
  date: string | null;
  account: NodeCore | null;
}

export function MetadataDateRow({ label, date, account }: MetadataDateRowProps) {
  const { formatDate } = useFormatDate();

  if (!date) {
    return (
      <MetadataRow label={label}>
        <MetadataRowValue>-</MetadataRowValue>
      </MetadataRow>
    );
  }

  return (
    <MetadataRow label={label}>
      <MetadataRowValue>
        <div className="truncate">
          {formatDate(date, "relative")}
          {account && (
            <>
              {" by "}
              <AccountName account={account} />
            </>
          )}
        </div>
        <div className="text-foreground-muted">{formatDate(date, "datetime")}</div>
      </MetadataRowValue>
    </MetadataRow>
  );
}

function AccountName({ account }: { account: NodeCore }) {
  const objectUrls = useObjectUrls();

  if (account.id === SYSTEM_ACCOUNT_ID) return account.display_label;

  const label = getNodeLabel(account);

  return (
    <Link to={objectUrls.details(account.__typename, account.id)} title={label}>
      {label}
    </Link>
  );
}
