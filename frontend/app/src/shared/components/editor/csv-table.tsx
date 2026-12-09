import { classNames } from "@/shared/utils/common";

interface CsvTableProps {
  content: string;
}

const parseRows = (
  text: string,
  literalQuotes: Set<number>
): { rows: string[][]; unclosedQuoteIndex: number | null } => {
  const rows: string[][] = [];
  let values: string[] = [];
  let current = "";
  let quotedLength: number | null = null;
  let openQuoteIndex: number | null = null;

  const endValue = () => {
    // Spaces and line breaks inside quotes belong to the value, only the padding around it is dropped.
    values.push(
      quotedLength === null
        ? current.trim()
        : current.slice(0, quotedLength) + current.slice(quotedLength).trimEnd()
    );
    current = "";
    quotedLength = null;
  };

  const endRow = () => {
    endValue();
    if (values.length > 1 || values[0] !== "") rows.push(values);
    values = [];
  };

  for (let index = 0; index < text.length; index++) {
    const char = text[index];
    if (openQuoteIndex !== null) {
      if (char === '"' && text[index + 1] === '"') {
        current += char;
        index++;
      } else if (char === '"') {
        openQuoteIndex = null;
        quotedLength = current.length;
      } else {
        current += char;
      }
    } else if (
      char === '"' &&
      quotedLength === null &&
      current.trim() === "" &&
      !literalQuotes.has(index)
    ) {
      // A quote opens a quoted value only at its start, so a stray quote such as 55" stays literal.
      current = "";
      openQuoteIndex = index;
    } else if (char === ",") {
      endValue();
    } else if (char === "\n") {
      endRow();
    } else {
      current += char;
    }
  }

  endRow();
  return { rows, unclosedQuoteIndex: openQuoteIndex };
};

export const parseCSV = (csv: string): string[][] => {
  const text = csv.trim().replace(/\r\n?/g, "\n");
  const literalQuotes = new Set<number>();
  let { rows, unclosedQuoteIndex } = parseRows(text, literalQuotes);
  // An unclosed quote would otherwise take in every following row, so it is read as a literal character instead.
  while (unclosedQuoteIndex !== null) {
    literalQuotes.add(unclosedQuoteIndex);
    ({ rows, unclosedQuoteIndex } = parseRows(text, literalQuotes));
  }
  const columnCount = rows.reduce((max, row) => Math.max(max, row.length), 0);
  return rows.map((row) =>
    row.length < columnCount ? [...row, ...Array(columnCount - row.length).fill("")] : row
  );
};

const cellStyle = "whitespace-pre border border-stone-600 px-4 py-3";

export function CsvTable({ content }: CsvTableProps) {
  const rows = parseCSV(content);

  if (!rows[0]) {
    return <div className="text-neutral-400 text-sm">No data available</div>;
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
