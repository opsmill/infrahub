import { Col } from "@/shared/components/container";
import { Badge } from "@/shared/components/ui/badge";
import { Link } from "@/shared/components/ui/link";

import { ContactOpsMill } from "@/entities/license/ui/contact-opsmill";
import { EnterpriseFeatures } from "@/entities/license/ui/enterprise-features";
import { LicenseEditionCard } from "@/entities/license/ui/license-edition-card";

const APACHE_LICENSE_URL = "https://www.apache.org/licenses/LICENSE-2.0";

/** What a Community deployment gains from Infrahub Enterprise and how to contact OpsMill about it. */
export function CommunityLicense() {
  return (
    <Col className="gap-6">
      <LicenseEditionCard
        edition="Infrahub Community"
        badge={<Badge variant="green">Open source</Badge>}
      >
        <p className="text-foreground-muted text-sm">
          Infrahub Community is available under the{" "}
          <Link to={APACHE_LICENSE_URL} target="_blank" rel="noopener noreferrer">
            Apache License 2.0
          </Link>
          . Its database, Neo4j Community Edition, is available under the GNU General Public License
          v3.
        </p>
      </LicenseEditionCard>

      <EnterpriseFeatures note="Keep existing data, integrations and automation when switching to Infrahub Enterprise." />

      <ContactOpsMill />
    </Col>
  );
}
