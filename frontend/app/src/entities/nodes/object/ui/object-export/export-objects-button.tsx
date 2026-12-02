import { Button, Tooltip } from "@infrahub/ui";
import { DownloadIcon } from "lucide-react";
import React from "react";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { useObjectExportSource } from "@/entities/nodes/object/ui/hooks/use-object-export-source";
import { ExportObjectsDialog } from "@/entities/nodes/object/ui/object-export/export-objects-dialog";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";

interface ExportObjectsButtonProps {
  baseFilters?: Filter[];
  columnOrder?: ReadonlyArray<string>;
}

export function ExportObjectsButton({ baseFilters, columnOrder }: ExportObjectsButtonProps) {
  const [isOpen, setIsOpen] = React.useState(false);
  const { canExport, kind, filters, sort, fields } = useObjectExportSource({
    baseFilters,
    columnOrder,
  });
  const { data: count } = useObjectsCount({ objectKind: kind, filters });

  if (!canExport) return null;

  const hasNoNodes = count === 0;

  return (
    <>
      <Tooltip message={hasNoNodes ? "No nodes match the filters" : undefined}>
        <Button
          variant="input"
          size="sm"
          isDisabledAndFocusable={hasNoNodes}
          onPress={() => setIsOpen(true)}
        >
          <DownloadIcon />
          Export
        </Button>
      </Tooltip>

      <ExportObjectsDialog
        kind={kind}
        fields={fields}
        filters={filters}
        sort={sort}
        isOpen={isOpen}
        onOpenChange={setIsOpen}
      />
    </>
  );
}
