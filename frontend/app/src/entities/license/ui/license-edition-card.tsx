import { Card } from "@infrahub/ui";
import type { ReactNode } from "react";

import { Row } from "@/shared/components/container";

interface LicenseEditionCardProps {
  edition: string;
  badge: ReactNode;
  action?: ReactNode;
  children: ReactNode;
}

/** The edition of the deployment and its license. */
export function LicenseEditionCard({ edition, badge, action, children }: LicenseEditionCardProps) {
  return (
    <Card variant="panel" className="gap-3 px-4 py-3">
      <Row className="flex-wrap">
        <h2 className="font-semibold text-base">{edition}</h2>
        {badge}
        {action && <div className="ml-auto">{action}</div>}
      </Row>

      {children}
    </Card>
  );
}
