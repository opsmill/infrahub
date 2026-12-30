import { ExternalLinkIcon } from "lucide-react";

import { Link } from "@/shared/components/ui/link";

export function ExternalLink({ href, children }: { href: string; children: string }) {
  return (
    <Link
      to={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1 text-sm"
    >
      {children}
      <ExternalLinkIcon className="size-3.5" aria-hidden="true" />
    </Link>
  );
}
