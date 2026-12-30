import { classNames } from "@/shared/utils/common";

interface CsvTableProps {
  content: string;
}

// Matches what String.prototype.trim removes, except the line break that ends a row.
const isSpace = (char: string | undefined) =>
  char !== undefined && char !== "\n" && char.trim() === "";

const skipSpaces = (text: string, index: number) => {
  let next = index;
  while (isSpace(text[next])) next++;
  return next;
};

const endsValueAt = (text: string, index: number) => {
  const next = skipSpaces(text, index);
  return next >= text.length || text[next] === "," || text[next] === "\n";
};

// Returns null when the quote does not enclose a whole value, so that it is read as a normal character.
const readQuotedValue = (text: string, start: number): { value: string; end: number } | null => {
  let value = "";
  for (let index = start + 1; index < text.length; index++) {
    if (text[index] !== '"') {
      value += text[index];
      continue;
    }
    if (text[index + 1] === '"') {
      value += '"';
      index++;
      continue;
    }
    return endsValueAt(text, index + 1) ? { value, end: skipSpaces(text, index + 1) } : null;
  }
  return null;
};

export const parseCSV = (csv: string): string[][] => {
  const text = csv.trim().replace(/\r\n?/g, "\n");
  const rows: string[][] = [];
  let values: string[] = [];
  let rowHasQuotedValue = false;

  let index = 0;
  while (index <= text.length) {
    const valueStart = skipSpaces(text, index);
    const quoted = text[valueStart] === '"' ? readQuotedValue(text, valueStart) : null;
    let end = valueStart;
    if (quoted) {
      // Spaces and line breaks inside quotes belong to the value.
      values.push(quoted.value);
      rowHasQuotedValue = true;
      end = quoted.end;
    } else {
      while (end < text.length && text[end] !== "," && text[end] !== "\n") end++;
      values.push(text.slice(valueStart, end).trim());
    }

    if (end >= text.length || text[end] === "\n") {
      if (values.length > 1 || values[0] !== "" || rowHasQuotedValue) rows.push(values);
      values = [];
      rowHasQuotedValue = false;
    }
    index = end + 1;
  }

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
