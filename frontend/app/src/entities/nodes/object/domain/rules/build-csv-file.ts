import type { CsvSeparator } from "@/entities/nodes/object/domain/model/object-export";

// Spreadsheet applications use the byte-order mark to read the file as UTF-8.
const BYTE_ORDER_MARK = "\uFEFF";
const LINE_END = "\r\n";
const QUOTE = '"';
const ESCAPED_QUOTE = '""';
const LINE_BREAK_CHARACTERS = ["\r", "\n"];

// A spreadsheet application runs a cell that starts with one of these characters as a formula.
const FORMULA_START_CHARACTERS = ["=", "+", "-", "@", "\t", "\r"];
const FORMULA_GUARD_PREFIX = "'";
const SIGNED_NUMBER_PATTERN = /^[+-]?\d+(\.\d+)?$/;

type BuildCsvFileParams = {
  header: readonly string[];
  rows: ReadonlyArray<readonly string[]>;
  separator: CsvSeparator;
};

const guardFormula = (value: string): string => {
  const startsLikeFormula = FORMULA_START_CHARACTERS.some((character) =>
    value.startsWith(character)
  );

  if (!startsLikeFormula || SIGNED_NUMBER_PATTERN.test(value)) {
    return value;
  }

  return `${FORMULA_GUARD_PREFIX}${value}`;
};

const quote = (value: string, separator: CsvSeparator): string => {
  const needsQuotes = [separator, QUOTE, ...LINE_BREAK_CHARACTERS].some((character) =>
    value.includes(character)
  );

  if (!needsQuotes) {
    return value;
  }

  return `${QUOTE}${value.replaceAll(QUOTE, ESCAPED_QUOTE)}${QUOTE}`;
};

const toCsvLine = (cells: readonly string[], separator: CsvSeparator): string =>
  `${cells.map((cell) => quote(guardFormula(cell), separator)).join(separator)}${LINE_END}`;

export const buildCsvFile = ({ header, rows, separator }: BuildCsvFileParams): string =>
  `${BYTE_ORDER_MARK}${[header, ...rows].map((cells) => toCsvLine(cells, separator)).join("")}`;
