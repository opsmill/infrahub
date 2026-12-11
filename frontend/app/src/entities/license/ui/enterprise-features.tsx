import { Card } from "@infrahub/ui";
import {
  GitPullRequestArrowIcon,
  KeyRoundIcon,
  LifeBuoyIcon,
  type LucideIcon,
  NetworkIcon,
  ScrollTextIcon,
  ServerIcon,
} from "lucide-react";

import { Row } from "@/shared/components/container";

import { ExternalLink } from "@/entities/license/ui/external-link";

interface EnterpriseFeature {
  icon: LucideIcon;
  title: string;
  description: string;
}

// The texts wait for a product and legal review; each claim comes from the Community vs Enterprise page of the documentation.
const ENTERPRISE_FEATURES: EnterpriseFeature[] = [
  {
    icon: KeyRoundIcon,
    title: "LDAP authentication",
    description: "Authenticate users against a directory such as Active Directory or OpenLDAP.",
  },
  {
    icon: GitPullRequestArrowIcon,
    title: "Change approvals",
    description: "Require a set number of approvals before a change can be merged.",
  },
  {
    icon: ScrollTextIcon,
    title: "Log forwarding",
    description: "Forward audit events and application logs to a SIEM over syslog.",
  },
  {
    icon: NetworkIcon,
    title: "High availability",
    description: "Clustering, and parallel database queries and merges for large deployments.",
  },
  {
    icon: ServerIcon,
    title: "Bare metal installation",
    description: "Install Infrahub directly on physical servers, without Docker or Kubernetes.",
  },
  {
    icon: LifeBuoyIcon,
    title: "Professional support",
    description: "Support backed by an SLA, with guaranteed response times.",
  },
];
const EDITIONS_COMPARISON_URL = "https://docs.infrahub.app/overview/community-vs-enterprise";

/** What Infrahub Enterprise adds to Infrahub Community, with a link to the comparison of the two editions. */
export function EnterpriseFeatures({ note }: { note?: string }) {
  return (
    <section aria-labelledby="enterprise-features" className="flex flex-col gap-3">
      <Row className="flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="enterprise-features" className="font-semibold text-base">
            Included in Infrahub Enterprise
          </h2>
          {note && <p className="text-foreground-muted text-sm">{note}</p>}
        </div>
        <ExternalLink href={EDITIONS_COMPARISON_URL}>Compare the editions</ExternalLink>
      </Row>

      <ul className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
        {ENTERPRISE_FEATURES.map(({ icon: FeatureIcon, title, description }) => (
          <li key={title}>
            <Card className="h-full flex-row items-start gap-3 p-3">
              <span className="rounded-lg bg-accent-surface p-2 text-accent">
                <FeatureIcon className="size-4" aria-hidden="true" />
              </span>
              <div>
                <h3 className="font-medium text-sm">{title}</h3>
                <p className="text-foreground-muted text-sm">{description}</p>
              </div>
            </Card>
          </li>
        ))}
      </ul>
    </section>
  );
}
