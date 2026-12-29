import { DiffBadge } from "@/shared/components/display/diff";
import { Icon } from "@/shared/components/display/icon";

export interface DiffNoFoundProps {
  diffStatus: string;
}

export function DiffNoFound({ diffStatus }: DiffNoFoundProps) {
  return (
    <div className="mt-10 flex flex-col items-center gap-5">
      <div className="inline-flex rounded-full bg-content p-3">
        <Icon icon="mdi:circle-off-outline" className="text-2xl text-custom-blue-800" />
      </div>

      <div className="text-center">
        <h1 className="font-semibold">
          No matches found for the status <DiffBadge status={diffStatus} />
        </h1>
        <p>Try adjusting the filter settings to include more results.</p>
      </div>
    </div>
  );
}
