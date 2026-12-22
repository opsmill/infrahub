import { Card, LinkButton } from "@infrahub/ui";
import { ExternalLinkIcon } from "lucide-react";

// shortcut: the pricing page has no link that opens its "Request a demo" form, add that fragment here once opsmill.com supports one.
const CONTACT_URL = "https://opsmill.com/pricing/";

export function ContactOpsMill() {
  return (
    <Card
      variant="panel"
      className="flex-row flex-wrap items-center justify-between gap-3 px-4 py-3"
    >
      <div>
        <h2 className="font-semibold text-base">Talk to us</h2>
        <p className="text-foreground-muted text-sm">
          Ask about licensing or about Infrahub Enterprise.
        </p>
      </div>

      <LinkButton variant="primary" href={CONTACT_URL} target="_blank" rel="noopener noreferrer">
        Contact us
        <ExternalLinkIcon className="size-4" aria-hidden="true" />
      </LinkButton>
    </Card>
  );
}
