import { useAtomValue } from "jotai";
import React from "react";

import { datetimeAtom } from "@/shared/stores/time.atom";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import type { CsvSeparator } from "@/entities/nodes/object/domain/model/object-export";
import { buildCsvFile } from "@/entities/nodes/object/domain/rules/build-csv-file";
import { getExportColumns } from "@/entities/nodes/object/domain/rules/get-export-columns";
import { getExportFileName } from "@/entities/nodes/object/domain/rules/get-export-file-name";
import { exportObjects } from "@/entities/nodes/object/domain/use-cases/export-objects";
import { EXPORT_PAGE_SIZE } from "@/entities/nodes/object/ui/queries/object-export.constants";
import type { Sort } from "@/entities/nodes/sort/domain/model/sort";
import type { FieldSchema } from "@/entities/schema/domain/model/schema";

const CSV_CONTENT_TYPE = "text/csv;charset=utf-8";
// Some browsers read the file from its object URL after the click returns, so the URL has to outlive
// the click by more than a single task.
const OBJECT_URL_LIFETIME_MS = 40_000;

type ExportState =
  | { status: "options" }
  | { status: "counting" }
  | { status: "reading"; read: number; total: number }
  | { status: "refused"; count: number; limit: number }
  | { status: "empty" }
  | { status: "failed"; message: string };

type StartExportParams = {
  kind: string;
  fields: FieldSchema[];
  filters: Filter[];
  sort: Sort[] | null;
  ids?: string[];
  separator: CsvSeparator;
  includeMetadata: boolean;
};

const downloadCsvFile = (content: string, fileName: string) => {
  const url = URL.createObjectURL(new Blob([content], { type: CSV_CONTENT_TYPE }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = fileName;
  // Some browsers ignore a click on a link that is not in the document.
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), OBJECT_URL_LIFETIME_MS);
};

const getErrorMessage = (error: unknown): string =>
  error instanceof Error ? error.message : String(error);

/**
 * Runs one export at a time and holds the dialog's state.
 *
 * `start` resolves to `true` once the file is downloaded; `cancel` stops the run and returns to the
 * options, and a run it stops never downloads.
 */
export function useExportObjects() {
  const { currentBranch } = useCurrentBranch();
  const datetime = useAtomValue(datetimeAtom);
  const [state, setState] = React.useState<ExportState>({ status: "options" });
  const controllerRef = React.useRef<AbortController | null>(null);

  // Leaving the page while an export runs must not download the file later.
  React.useEffect(() => () => controllerRef.current?.abort(), []);

  const start = async ({
    kind,
    fields,
    filters,
    sort,
    ids,
    separator,
    includeMetadata,
  }: StartExportParams): Promise<boolean> => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    const branchName = currentBranch.name;
    const atDate = datetime ?? new Date();
    const columns = getExportColumns({ fields, includeMetadata });

    setState({ status: "counting" });

    try {
      const result = await exportObjects({
        kind,
        columns,
        filters,
        sort,
        ids,
        includeMetadata,
        limit: EXPORT_PAGE_SIZE,
        branchName,
        atDate,
        signal: controller.signal,
        onProgress: (read, total) => {
          if (!controller.signal.aborted) setState({ status: "reading", read, total });
        },
      });

      if (controller.signal.aborted) return false;

      switch (result.status) {
        case "completed": {
          const file = buildCsvFile({
            header: columns.map((column) => column.name),
            rows: result.rows,
            separator,
          });
          downloadCsvFile(file, getExportFileName(kind, branchName, atDate));
          return true;
        }
        case "refused":
          setState({ status: "refused", count: result.count, limit: result.limit });
          return false;
        case "empty":
          setState({ status: "empty" });
          return false;
        case "cancelled":
          return false;
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        setState({ status: "failed", message: getErrorMessage(error) });
      }
      return false;
    }
  };

  const cancel = () => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setState({ status: "options" });
  };

  return { state, start, cancel };
}
