import type { ReactNode } from "react";
import { Link } from "react-router";

import NoDataFound from "@/shared/components/errors/no-data-found";
import { classNames } from "@/shared/utils/common";

type tRowValue = {
  value: unknown;
  display: ReactNode;
  /** Opens this cell's own page instead of the row's. */
  link?: string;
};

export type tColumn = {
  name: string;
  label: string;
};

type tRow = {
  link?: string;
  values: Record<string, string | number | tRowValue>;
};

type TableProps = {
  columns: tColumn[];
  rows: tRow[];
  className?: string;
};

export const Table = ({ columns, rows, className }: TableProps) => {
  return (
    <>
      <table
        className={classNames(
          "w-full table-auto border-spacing-0 rounded-md border border-border-strong",
          className
        )}
      >
        <thead className="rounded-md border-border-strong border-b bg-table-cell-pinned text-left">
          <tr>
            {columns.map((column) => (
              <th
                key={column.name}
                scope="col"
                className="p-2 font-semibold text-foreground text-xs"
              >
                {column.label}
              </th>
            ))}
          </tr>
        </thead>

        <tbody className="bg-table-cell text-left">
          {rows.map((row, index: number) => (
            <tr
              key={index}
              className={classNames(
                "h-9 border-b",
                row.link ? "cursor-pointer hover:bg-highlight" : ""
              )}
            >
              {columns.map((column, index) => {
                const cellLink = getCellLink(row.values[column.name]) ?? row.link;
                return (
                  <td key={index} className="p-0">
                    {cellLink && (
                      <Link
                        className="whitespace-wrap flex items-center px-2 py-1 text-foreground text-xs"
                        to={cellLink}
                      >
                        {renderRowValue(row.values[column.name])}
                      </Link>
                    )}

                    {!cellLink && (
                      <div className="whitespace-wrap flex items-center px-2 py-1 text-foreground text-xs">
                        {renderRowValue(row.values[column.name])}
                      </div>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>

      {!rows?.length && <NoDataFound message="No items" />}
    </>
  );
};

const getCellLink = (data: string | number | tRowValue | undefined): string | undefined => {
  if (!data || typeof data !== "object") return undefined;
  return data.link;
};

const renderRowValue = (data: string | number | tRowValue): ReactNode => {
  if (!data) return "-";

  if (typeof data === "string" || typeof data === "number") return data;

  if ("display" in data) return data.display as ReactNode;

  return "-";
};
