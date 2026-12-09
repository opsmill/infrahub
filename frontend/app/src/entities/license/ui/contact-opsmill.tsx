import { Card, LinkButton } from "@infrahub/ui";
import { MailIcon } from "lucide-react";

const LICENSE_CONTACT = {
  label: "license@opsmill.com",
  href: "mailto:license@opsmill.com",
} as const;

export function ContactOpsMill() {
  return (
    <Card
      variant="panel"
      className="flex-row flex-wrap items-center justify-between gap-3 px-4 py-3"
    >
      <div>
        <h2 className="font-semibold text-base">Contact OpsMill</h2>
        <p className="text-foreground-muted text-sm">
          For questions about your license or about Infrahub Enterprise, contact OpsMill.
        </p>
      </div>

      <LinkButton variant="primary" href={LICENSE_CONTACT.href}>
        <MailIcon className="size-4" aria-hidden="true" />
        {LICENSE_CONTACT.label}
      </LinkButton>
    </Card>
  );
}
