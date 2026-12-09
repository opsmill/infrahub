import { describe, expect, test } from "vitest";

import { parseCSV } from "@/shared/components/editor/csv-table";

describe("parseCSV", () => {
  test("keeps a line break inside a quoted field in the same cell", () => {
    expect(parseCSV('Name,Address\n"Jane","1 Main St\nSpringfield"\nJohn,2 Side St')).toEqual([
      ["Name", "Address"],
      ["Jane", "1 Main St\nSpringfield"],
      ["John", "2 Side St"],
    ]);
  });

  test("turns two double quotes inside a quoted field into one", () => {
    expect(parseCSV('Name\n"Jane ""JJ"" Doe"')).toEqual([["Name"], ['Jane "JJ" Doe']]);
  });

  test("keeps a quote in the middle of an unquoted field as a literal character", () => {
    expect(parseCSV('Item,Size\nTV,55" screen\nPhone,6 inch')).toEqual([
      ["Item", "Size"],
      ["TV", '55" screen'],
      ["Phone", "6 inch"],
    ]);
  });

  test("ends rows on CRLF and on a bare CR", () => {
    expect(parseCSV('a,b\r\n"l1\r\nl2",2\r\nx,3\ry,4\r\n')).toEqual([
      ["a", "b"],
      ["l1\nl2", "2"],
      ["x", "3"],
      ["y", "4"],
    ]);
  });

  test("skips empty lines", () => {
    expect(parseCSV("a,b\n\nx,1\n\n")).toEqual([
      ["a", "b"],
      ["x", "1"],
    ]);
  });

  test("pads short rows to the widest row", () => {
    expect(parseCSV("a,b,c\nx\ny,1,2,3")).toEqual([
      ["a", "b", "c", ""],
      ["x", "", "", ""],
      ["y", "1", "2", "3"],
    ]);
  });

  test("keeps an empty quoted field as an empty cell", () => {
    expect(parseCSV('a,b,c\n"",x,""')).toEqual([
      ["a", "b", "c"],
      ["", "x", ""],
    ]);
  });

  test("reads an unclosed quote as a literal character instead of joining the following rows", () => {
    expect(parseCSV('a,b\n"open,c\nd,e')).toEqual([
      ["a", "b"],
      ['"open', "c"],
      ["d", "e"],
    ]);
  });

  test("keeps spaces and line breaks inside quotes and drops the padding around them", () => {
    expect(parseCSV('a,b\n  "  padded\n"  ,x')).toEqual([
      ["a", "b"],
      ["  padded\n", "x"],
    ]);
  });

  test("returns no rows for an empty file", () => {
    expect(parseCSV("  \n\r\n")).toEqual([]);
  });
});
