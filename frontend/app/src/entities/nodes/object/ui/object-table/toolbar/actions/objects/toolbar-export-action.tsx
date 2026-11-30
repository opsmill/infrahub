import { Button } from "@infrahub/ui";
import { DownloadIcon } from "lucide-react";
import React from "react";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { useObjectExportSource } from "@/entities/nodes/object/ui/hooks/use-object-export-source";
import { ExportObjectsDialog } from "@/entities/nodes/object/ui/object-export/export-objects-dialog";
import { ObjectTableContext } from "@/entities/nodes/object/ui/object-table/object-table-context";

interface ToolbarExportActionProps {
  selectedRows: Array<NodeCore>;
}

function ToolbarExportButton({ selectedRows }: ToolbarExportActionProps) {
  const [isOpen, setIsOpen] = React.useState(false);
  const { canExport, kind, filters, sort, fields } = useObjectExportSource();

  if (!canExport) return null;

  return (
    <>
      <Button variant="outline" size="xs" onPress={() => setIsOpen(true)}>
        <DownloadIcon className="size-3" />
        Export
      </Button>

      <ExportObjectsDialog
        kind={kind}
        fields={fields}
        filters={filters}
        sort={sort}
        ids={selectedRows.map((row) => row.id)}
        isOpen={isOpen}
        onOpenChange={setIsOpen}
      />
    </>
  );
}

/** Exports the selected rows of a list view; a table whose columns ignore the column-visibility params offers no export. */
export function ToolbarExportAction({ selectedRows }: ToolbarExportActionProps) {
  const context = React.use(ObjectTableContext);

  if (!context?.supportsColumnVisibility) return null;

  return <ToolbarExportButton selectedRows={selectedRows} />;
}
