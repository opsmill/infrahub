import { atomWithStorage } from "jotai/utils";

import {
  type CsvSeparator,
  DEFAULT_CSV_SEPARATOR,
} from "@/entities/nodes/object/domain/model/object-export";

/** The column separator last chosen in the export dialog; local storage can hold any value, so readers validate it. */
export const csvSeparatorAtom = atomWithStorage<CsvSeparator>(
  "csv-export-separator",
  DEFAULT_CSV_SEPARATOR,
  undefined,
  { getOnInit: true }
);
