import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";

import { useProposedChange } from "@/entities/proposed-changes/ui/hooks/use-proposed-change";

import { DataConflict, isDataConflict } from "./data-conflict";

interface DataIntegrityConflictsProps {
  conflicts: unknown[];
}

export const DataIntegrityConflicts = ({ conflicts }: DataIntegrityConflictsProps) => {
  const proposedChange = useProposedChange();

  return (
    <div className="rounded-md border bg-content p-2">
      <div className="grid grid-cols-3">
        <Badge variant="green" className="col-start-2 col-end-3 bg-transparent">
          <Icon icon="mdi:layers-triple" className="mr-1" />{" "}
          {proposedChange.destination_branch?.value}
        </Badge>

        <Badge variant="blue" className="bg-transparent">
          <Icon icon="mdi:layers-triple" className="mr-1" /> {proposedChange.source_branch?.value}
        </Badge>
      </div>

      <div>
        {conflicts.filter(isDataConflict).map((conflict) => (
          <DataConflict key={conflict.id} {...conflict} />
        ))}
      </div>
    </div>
  );
};
