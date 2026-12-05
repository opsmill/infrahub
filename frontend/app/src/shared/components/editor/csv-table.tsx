import { classNames } from "@/shared/utils/common";

interface CsvTableProps {
  content: string;
}

const parseCSV = (csv: string): string[][] => {
  const text = csv.trim();
  const rows: string[][] = [];
  let values: string[] = [];
  let current = "";
  let inQuotes = false;

  for (let index = 0; index < text.length; index++) {
    const char = text[index];
    if (inQuotes && char === '"' && text[index + 1] === '"') {
      current += char;
      index++;
    } else if (char === '"') {
      inQuotes = !inQuotes;
    } else if (char === "," && !inQuotes) {
      values.push(current.trim());
      current = "";
    } else if (char === "\n" && !inQuotes) {
      values.push(current.trim());
      rows.push(values);
      values = [];
      current = "";
    } else {
      current += char;
    }
  }
  values.push(current.trim());
  rows.push(values);
  return rows;
};

const cellStyle = "whitespace-nowrap border border-stone-600 px-4 py-3";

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
