import { TZDate } from "@date-fns/tz";
import { format } from "date-fns";

import { EXPORT_TIME_ZONE } from "@/entities/nodes/object/domain/model/object-export";

const TIMESTAMP_PATTERN = "yyyy-MM-dd'T'HH-mm-ss'Z'";
const FORBIDDEN_FILE_NAME_CHARACTERS = /[/\\:*?"<>|\p{Cc}]/gu;
const FORBIDDEN_CHARACTER_REPLACEMENT = "-";
const CSV_FILE_EXTENSION = ".csv";

const toFileNamePart = (value: string): string =>
  value.replaceAll(FORBIDDEN_FILE_NAME_CHARACTERS, FORBIDDEN_CHARACTER_REPLACEMENT);

export const getExportFileName = (kind: string, branchName: string, atDate: Date): string => {
  const timestamp = format(new TZDate(atDate, EXPORT_TIME_ZONE), TIMESTAMP_PATTERN);

  return `${toFileNamePart(kind)}_${toFileNamePart(branchName)}_${timestamp}${CSV_FILE_EXTENSION}`;
};
