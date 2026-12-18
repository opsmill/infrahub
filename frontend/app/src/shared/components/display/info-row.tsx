import { CopyToClipboardButton } from "@/shared/components/buttons/copy-to-clipboard-button";
import { Row } from "@/shared/components/container";
import { Skeleton } from "@/shared/components/loading/skeleton";

const UNAVAILABLE = "N/A";

interface InfoRowProps {
  label: string;
  value: string | null;
  isLoading?: boolean;
  isCopyable?: boolean;
}

/** A label and its value on one line, with an optional button that copies the value. */
export function InfoRow({ label, value, isLoading, isCopyable = false }: InfoRowProps) {
  return (
    <Row className="min-h-7 justify-between gap-4">
      <span className="text-foreground-muted text-sm">{label}</span>
      <Row>
        {isLoading ? (
          <Skeleton className="h-7 w-20" />
        ) : (
          <>
            <span className="text-foreground text-sm">{value}</span>
            {isCopyable && value && value !== UNAVAILABLE && (
              <CopyToClipboardButton data={value} aria-label={`Copy ${label}`} />
            )}
          </>
        )}
      </Row>
    </Row>
  );
}
