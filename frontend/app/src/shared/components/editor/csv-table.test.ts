import { describe, expect, test } from "vitest";

import { parseCSV } from "@/shared/components/editor/csv-table";

describe("parseCSV", () => {
  test("keeps a line break inside a quoted value in the same cell", () => {
    // GIVEN
    const csv = 'Name,Address\n"Jane","1 Main St\nSpringfield"\nJohn,2 Side St';

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([
      ["Name", "Address"],
      ["Jane", "1 Main St\nSpringfield"],
      ["John", "2 Side St"],
    ]);
  });

  test("turns two double quotes inside a quoted value into one", () => {
    // GIVEN
    const csv = 'Name\n"Jane ""JJ"" Doe"';

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([["Name"], ['Jane "JJ" Doe']]);
  });

  test("keeps a quote in the middle of an unquoted value as a normal character", () => {
    // GIVEN
    const csv = 'Item,Size\nTV,55" screen\nPhone,6 inch';

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([
      ["Item", "Size"],
      ["TV", '55" screen'],
      ["Phone", "6 inch"],
    ]);
  });

  test("reads a quote that is never closed as a normal character", () => {
    // GIVEN
    const csv = 'a,b\n"open,c\nd,e';

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([
      ["a", "b"],
      ['"open', "c"],
      ["d", "e"],
    ]);
  });

  test("does not let a later quoted value close a stray quote", () => {
    // GIVEN
    const csv = 'Name,Note\nA,"TBD\nB,ok\nC,"quoted, value"\nD,x';

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([
      ["Name", "Note"],
      ["A", '"TBD'],
      ["B", "ok"],
      ["C", "quoted, value"],
      ["D", "x"],
    ]);
  });

  test("keeps a stray quote as text when the next quote is followed by more of its value", () => {
    // GIVEN
    const csv = 'a,b\n"abc,def\nx,55" screen\ny,z';

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([
      ["a", "b"],
      ['"abc', "def"],
      ["x", '55" screen'],
      ["y", "z"],
    ]);
  });

  test("reads a stray quote up to a later value that ends with a quote as one quoted value", () => {
    // GIVEN
    const csv = 'a,b\n"abc,def\nx,55"\ny,z';

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([
      ["a", "b"],
      ["abc,def\nx,55", ""],
      ["y", "z"],
    ]);
  });

  test("skips a non-breaking space before an opening quote and after a closing quote", () => {
    // GIVEN
    const csv = 'a,b,c\n "q",z,1\n"a,b" ,z,2';

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([
      ["a", "b", "c"],
      ["q", "z", "1"],
      ["a,b", "z", "2"],
    ]);
  });

  test("ends rows on CRLF and on a carriage return alone", () => {
    // GIVEN
    const csv = 'a,b\r\n"l1\r\nl2",2\r\nx,3\ry,4\r\n';

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([
      ["a", "b"],
      ["l1\nl2", "2"],
      ["x", "3"],
      ["y", "4"],
    ]);
  });

  test("skips empty lines", () => {
    // GIVEN
    const csv = "a,b\n\nx,1\n\n";

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([
      ["a", "b"],
      ["x", "1"],
    ]);
  });

  test("keeps a row whose only value is an empty quoted value", () => {
    // GIVEN
    const csv = 'Name\n""\nBob';

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([["Name"], [""], ["Bob"]]);
  });

  test("fills rows that are shorter than the header with empty cells", () => {
    // GIVEN
    const csv = "a,b,c\nx\ny,1,2,3";

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([
      ["a", "b", "c"],
      ["x", "", ""],
      ["y", "1", "2", "3"],
    ]);
  });

  test("keeps an empty quoted value as an empty cell", () => {
    // GIVEN
    const csv = 'a,b,c\n"",x,""';

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([
      ["a", "b", "c"],
      ["", "x", ""],
    ]);
  });

  test("keeps spaces and line breaks inside quotes and drops the spaces around them", () => {
    // GIVEN
    const csv = 'a,b\n  "  padded\n"  ,x';

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([
      ["a", "b"],
      ["  padded\n", "x"],
    ]);
  });

  test("returns no rows for an empty file", () => {
    // GIVEN
    const csv = "  \n\r\n";

    // WHEN
    const rows = parseCSV(csv);

    // THEN
    expect(rows).toEqual([]);
  });
});
