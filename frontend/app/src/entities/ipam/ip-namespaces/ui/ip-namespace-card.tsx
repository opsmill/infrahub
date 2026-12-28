import { Link } from "react-router";

import { Row } from "@/shared/components/container";
import { Badge } from "@/shared/components/ui/badge";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import type { IpNamespace } from "@/entities/ipam/ip-namespaces/domain/use-cases/get-ip-namespace-list";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";

export interface IpNamespaceCardProps {
  ipNamespace: IpNamespace;
}

const CARD_STYLES = {
  container: classNames(
    "flex flex-col gap-2 rounded-lg border bg-card p-4 shadow-card",
    "transition-all hover:border-ring",
    focusVisibleStyle
  ),
  title: "text-lg font-semibold truncate",
  badge: "px-3 py-1.5 bg-accent/10 text-accent font-medium rounded-full",
  description: "text-sm text-foreground-muted",
};

export function IpNamespaceCard({ ipNamespace }: IpNamespaceCardProps) {
  const objectUrls = useObjectUrls();
  const { id, __typename, description, ip_prefixes, ip_addresses } = ipNamespace;
  const detailsUrl = objectUrls.details(__typename, id);
  const nodeLabel = getNodeLabel(ipNamespace);

  return (
    <Link to={detailsUrl} className={CARD_STYLES.container}>
      <h2 className={CARD_STYLES.title}>{nodeLabel}</h2>
      <Row>
        <Badge className={CARD_STYLES.badge}>{pluralize(ip_prefixes.count, "Prefix", "es")}</Badge>
        <Badge className={CARD_STYLES.badge}>
          {pluralize(ip_addresses.count, "Address", "es")}
        </Badge>
        <p className={CARD_STYLES.description}>{description?.value}</p>
      </Row>
    </Link>
  );
}
