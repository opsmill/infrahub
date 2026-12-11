import { classNames } from "@/shared/utils/common";

interface CsvTableProps {
  content: string;
}

const isSpace = (char: string | undefined) => char === " " || char === "\t";

const endsValueAt = (text: string, index: number) => {
  let next = index;
  while (isSpace(text[next])) next++;
  return next >= text.length || text[next] === "," || text[next] === "\n";
};

export const parseCSV = (csv: string): string[][] => {
  const text = csv.trim().replace(/\r\n?/g, "\n");
  const rows: string[][] = [];
  let values: string[] = [];
  let current = "";
  let isQuotedValue = false;
  let rowHasQuotedValue = false;
  let openQuoteIndex: number | null = null;
  let textBeforeQuote = "";

  const endValue = () => {
    // Spaces and line breaks inside quotes belong to the value.
    values.push(isQuotedValue ? current : current.trim());
    current = "";
    isQuotedValue = false;
  };

  const endRow = () => {
    endValue();
    if (values.length > 1 || values[0] !== "" || rowHasQuotedValue) rows.push(values);
    values = [];
    rowHasQuotedValue = false;
  };

  // A quote that never closes a whole value is a normal character, so the scan resumes right after it.
  const readOpeningQuoteAsText = (quoteIndex: number) => {
    current = `${textBeforeQuote}"`;
    openQuoteIndex = null;
    return quoteIndex + 1;
  };

  let index = 0;
  while (index < text.length || openQuoteIndex !== null) {
    if (index >= text.length && openQuoteIndex !== null) {
      index = readOpeningQuoteAsText(openQuoteIndex);
      continue;
    }

    const char = text[index];
    if (openQuoteIndex !== null) {
      if (char === '"' && text[index + 1] === '"') {
        current += char;
        index++;
      } else if (char === '"' && endsValueAt(text, index + 1)) {
        openQuoteIndex = null;
        isQuotedValue = true;
        rowHasQuotedValue = true;
      } else if (char === '"') {
        index = readOpeningQuoteAsText(openQuoteIndex);
        continue;
      } else {
        current += char;
      }
    } else if (char === '"' && !isQuotedValue && current.trim() === "") {
      textBeforeQuote = current;
      current = "";
      openQuoteIndex = index;
    } else if (char === ",") {
      endValue();
    } else if (char === "\n") {
      endRow();
    } else if (!isQuotedValue) {
      current += char;
    }
    index++;
  }
  endRow();

  const columnCount = rows[0]?.length ?? 0;
  return rows.map((row) =>
    row.length < columnCount ? [...row, ...Array(columnCount - row.length).fill("")] : row
  );
};

const cellStyle = "whitespace-pre border border-stone-600 px-4 py-3";

export function CsvTable({ content }: CsvTableProps) {
  const rows = parseCSV(content);

  if (!rows[0]) {
    return <div className="text-neutral-400 text-sm">This CSV file is empty.</div>;
  }

  const headers = rows[0];
  const dataRows = rows.slice(1);

  return (
    <table className="border-collapse text-sm">
      <thead className="bg-neutral-900">
        <tr>
          {headers.map((header, index) => (
            <th
              key={index}
              className={classNames(cellStyle, "font-semibold text-xs uppercase tracking-wider")}
            >
              {header}
            </th>
          ))}
        </tr>
      </thead>

      <tbody>
        {dataRows.map((row, rowIndex) => (
          <tr key={rowIndex} className="hover:bg-neutral-900">
            {row.map((cell, cellIndex) => (
              <td key={cellIndex} className={cellStyle}>
                {cell}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
